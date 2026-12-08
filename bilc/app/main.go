// Command bilc-app is a small window over the bilc CLI (BILC.md, "Desktop app"). It walks a player
// through three steps (get Ollama, add a model, connect to their account) and then plays, running
// `ollama` and `bilc` commands for them and saying in plain words what happened.
package main

import (
	"context"
	_ "embed"
	"errors"
	"fmt"
	"image/color"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync"
	"time"

	"fyne.io/fyne/v2"
	"fyne.io/fyne/v2/app"
	"fyne.io/fyne/v2/canvas"
	"fyne.io/fyne/v2/container"
	"fyne.io/fyne/v2/dialog"
	"fyne.io/fyne/v2/layout"
	"fyne.io/fyne/v2/theme"
	"fyne.io/fyne/v2/widget"
)

//go:embed logo.svg
var logoSVG []byte

// Set at release time with -ldflags "-X main.siteURL=https://...", like bilc's server URL.
var (
	siteURL = "http://localhost:3000"
	version = "dev"
)

const (
	installBilc     = "curl -fsSL https://raw.githubusercontent.com/chickenfaight/chickenfaight/main/bilc/install.sh | sh"
	windowsDownload = "https://github.com/chickenfaight/chickenfaight/releases/latest/download/bilc-app_windows_amd64.exe"
	maxLogLines     = 300
	maxModels       = 16
)

// Small models that debate well on an ordinary laptop, with their download sizes.
type suggestion struct{ name, label string }

var suggestions = []suggestion{
	{"llama3.2:3b", "Llama 3.2 3B  ·  2.0 GB  ·  recommended"},
	{"qwen3:1.7b", "Qwen3 1.7B  ·  1.4 GB  ·  smallest"},
	{"gemma3:4b", "Gemma 3 4B  ·  3.3 GB"},
	{"llama3.1:8b", "Llama 3.1 8B  ·  4.9 GB  ·  needs 8 GB+ memory"},
}

const otherModel = "Another model (type its name)…"

type note int

const (
	info note = iota
	good
	bad
)

// onUI runs f on the UI thread. Tests swap it for one that holds a lock, because the test driver
// runs fyne.Do inline on whichever goroutine calls it.
var onUI = fyne.Do

type ui struct {
	app    fyne.App
	window fyne.Window
	run    *runner

	logMu      sync.Mutex
	logLines   []string
	logQueued  bool // a redraw is scheduled
	logText    *widget.TextGrid
	logPane    *container.Scroll
	logBox     fyne.CanvasObject
	logShowing bool

	s          state
	checked    bool
	refreshing sync.WaitGroup // background refreshes, which tests wait for

	tools, models, pairing *card
	content                *fyne.Container
	playCard               fyne.CanvasObject

	toolsText                  *widget.Label
	installOllama, installCLI  *widget.Button
	offeredList                *fyne.Container
	addChoice                  *widget.Select
	addLabels                  map[string]string // choice label → model name
	addOther                   *widget.Entry
	addButton                  *widget.Button
	addHeading                 *widget.Label
	cancelButton               *widget.Button
	codeEntry, nameEntry       *widget.Entry
	pairForm, pairedBox        *fyne.Container
	playDot                    *canvas.Circle
	playStatus                 *canvas.Text
	playDetail                 *widget.Label
	playButton, openPlay       *widget.Button
	update                     *widget.Button
	serverEntry, siteEntry     *widget.Entry
	actions, rowActions        []*widget.Button
	busy, serving, restartPlay bool
	cancel                     context.CancelFunc
	runErr                     string
	watching                   bool
	ollamaOwned                *exec.Cmd
	stopped                    func() // for tests: called once `bilc run` has stopped
}

func main() {
	extendPath()
	id, title := instance(os.Getenv("BILC_APP_INSTANCE"))
	// One copy per user (per dev.sh instance): a second one, e.g. started by a website link,
	// hands the link to the first and quits.
	link := linkArg(os.Args[1:])
	socket, socketErr := linkSocket()
	if socketErr == nil && forwardLink(socket, link) {
		return
	}
	a := app.NewWithID(id)
	a.Settings().SetTheme(appTheme{})
	logo := fyne.NewStaticResource("logo.svg", logoSVG)
	a.SetIcon(logo)
	w := a.NewWindow(title)
	u := &ui{app: a, window: w}
	u.run = &runner{log: u.appendLog, bilc: findBilc()}
	w.SetContent(u.build(logo))
	w.Resize(fyne.NewSize(540, 780))
	w.SetCloseIntercept(u.quit)
	u.refresh()
	if socketErr == nil {
		if listener, err := listenForLinks(socket, func(raw string) { onUI(func() { u.openLink(raw) }) }); err == nil {
			defer listener.Close()
		}
	}
	go registerLinks()
	if link != "" {
		a.Lifecycle().SetOnStarted(func() { onUI(func() { u.openLink(link) }) })
	}
	w.ShowAndRun()
}

// instance sets up a separate copy of the app for testing (dev.sh): its own settings and window
// title, and, unless BILC_CONFIG_DIR says otherwise, its own bilc config, so it's its own device.
func instance(name string) (id, title string) {
	id, title = "com.chickenfaight.bilc", "BILC · Chicken fAIght"
	if name == "" || strings.ContainsFunc(name, func(r rune) bool {
		return !(r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r >= '0' && r <= '9')
	}) {
		return id, title
	}
	if os.Getenv("BILC_CONFIG_DIR") == "" {
		if base, err := os.UserConfigDir(); err == nil {
			_ = os.Setenv("BILC_CONFIG_DIR", filepath.Join(base, "chickenfaight", "bilc-instances", name))
		}
	}
	return id + "." + name, title + " (" + name + ")"
}

// --- Layout --------------------------------------------------------------------------------

func (u *ui) build(logo fyne.Resource) fyne.CanvasObject {
	icon := canvas.NewImageFromResource(logo)
	icon.FillMode = canvas.ImageFillContain
	icon.SetMinSize(fyne.NewSize(48, 48))
	title := canvas.NewText("BILC", inkColor)
	title.TextSize, title.TextStyle = 22, fyne.TextStyle{Bold: true}
	header := container.NewBorder(nil, nil, icon, nil, container.NewVBox(title,
		mutedText("Play Chicken fAIght debates with an AI model running on this computer. Three steps, then press Start.")))

	u.tools = newCard(1, "Get Ollama", u.buildTools(), u.render, u.relayout)
	u.tools.fixed = true // nothing to change once Ollama is installed
	u.models = newCard(2, "Add a model", u.buildModels(), u.render, u.relayout)
	u.models.progressEnd.Add(u.cancelButton)
	u.pairing = newCard(3, "Connect to your account", u.buildPairing(), u.render, u.relayout)

	u.content = container.NewVBox(header, u.tools.object, u.models.object, u.pairing.object, u.buildPlay(), u.buildDetails())
	u.render()
	return container.NewVScroll(container.NewPadded(u.content))
}

func (u *ui) buildTools() fyne.CanvasObject {
	u.toolsText = mutedText("")
	u.installOllama = u.button("Install Ollama", u.installOllamaNow)
	u.installOllama.Importance = widget.HighImportance
	u.installCLI = u.button("Install BILC", u.installBilcNow)
	check := u.button("Check again", u.refresh)
	return container.NewVBox(u.toolsText, container.NewHBox(u.installOllama, u.installCLI, check))
}

func (u *ui) buildModels() fyne.CanvasObject {
	u.offeredList = container.NewVBox()
	u.addChoice = widget.NewSelect(nil, func(choice string) {
		if choice == otherModel {
			u.addOther.Show()
			u.window.Canvas().Focus(u.addOther)
		} else {
			u.addOther.Hide()
		}
	})
	u.addChoice.PlaceHolder = "Choose a model"
	u.addOther = widget.NewEntry()
	u.addOther.SetPlaceHolder("Model name from ollama.com/library, e.g. mistral:7b")
	u.addOther.OnSubmitted = func(string) { u.addModel() }
	u.addOther.Hide()
	u.addButton = u.button("Add", u.addModel)
	u.addHeading = faintLabel("Add another model")
	u.cancelButton = widget.NewButton("Cancel", func() {
		if u.cancel != nil {
			u.cancel()
		}
	})
	u.cancelButton.Hide()
	return container.NewVBox(
		u.offeredList,
		u.addHeading,
		container.NewBorder(nil, nil, nil, u.addButton, u.addChoice),
		u.addOther,
		mutedText("You pick which of your models plays each time you join a debate. Smaller models answer faster."),
	)
}

func (u *ui) buildPairing() fyne.CanvasObject {
	getCode := u.button("Get a code", func() {
		u.openSite("/bilc")
		u.pairing.say("The website opened. Sign in if it asks, press Get pairing code, then copy the code here.", info)
	})
	u.codeEntry = widget.NewEntry()
	u.codeEntry.SetPlaceHolder("Paste the code, e.g. ABCD-EFGH")
	u.codeEntry.OnSubmitted = func(string) { u.pair() }
	connect := u.button("Connect", u.pair)
	connect.Importance = widget.HighImportance
	host, _ := os.Hostname()
	u.nameEntry = widget.NewEntry()
	u.nameEntry.SetText(host)
	u.pairForm = container.NewVBox(
		mutedText("1. Press Get a code. The website opens; sign in if it asks.\n2. Paste the code it shows below and press Connect."),
		container.NewHBox(getCode),
		container.NewBorder(nil, nil, nil, connect, u.codeEntry),
		container.NewBorder(nil, nil, faintLabel("Computer name"), nil, u.nameEntry),
	)
	disconnect := u.button("Disconnect…", u.unpair)
	u.pairedBox = container.NewVBox(
		mutedText("To use a different account, disconnect, then connect again with a code from that account."),
		container.NewHBox(disconnect),
	)
	return container.NewVBox(u.pairForm, u.pairedBox)
}

func (u *ui) buildPlay() fyne.CanvasObject {
	u.playDot = canvas.NewCircle(faintColor)
	dot := container.NewGridWrap(fyne.NewSize(14, 14), u.playDot)
	u.playStatus = canvas.NewText("Off", inkColor)
	u.playStatus.TextSize, u.playStatus.TextStyle = 20, fyne.TextStyle{Bold: true}
	u.playDetail = mutedText("")
	u.playButton = widget.NewButton("Start", u.togglePlay)
	u.playButton.Importance = widget.HighImportance
	u.openPlay = widget.NewButton("Open the Play page", func() { u.openSite("/") })
	chickens := widget.NewButton("Name your models and pick their chickens on the website", func() { u.openSite("/bilc") })
	chickens.Importance = widget.LowImportance
	chickens.Alignment = widget.ButtonAlignLeading
	u.update = widget.NewButton("A newer BILC app is out. Get it", func() { u.openSite("/bilc") })
	u.update.Importance = widget.WarningImportance
	u.update.Hide()
	heading := canvas.NewText("Play", inkColor)
	heading.TextSize, heading.TextStyle = 16, fyne.TextStyle{Bold: true}
	status := container.NewHBox(container.NewCenter(dot), u.playStatus)
	u.openPlay.Importance = widget.MediumImportance
	body := container.NewVBox(heading, status, u.playDetail,
		container.NewBorder(nil, nil, nil, u.openPlay, u.playButton), chickens, u.update)
	bg := canvas.NewRectangle(surfaceColor)
	bg.CornerRadius, bg.StrokeColor, bg.StrokeWidth = 14, lineColor, 1
	u.playCard = container.NewStack(bg, container.NewPadded(container.NewPadded(body)))
	u.setPlay(faintColor, "Off", "")
	return u.playCard
}

func (u *ui) buildDetails() fyne.CanvasObject {
	// A TextGrid, not a wrapping Label: the log redraws often, and wrapping hundreds of lines is slow.
	u.logText = widget.NewTextGridFromString("Nothing yet.")
	u.logPane = container.NewScroll(u.logText)
	u.logPane.SetMinSize(fyne.NewSize(0, 220))
	u.logBox = container.NewStack(rounded(insetColor), container.NewPadded(u.logPane))
	u.logShowing = true

	u.serverEntry = widget.NewEntry()
	u.serverEntry.SetPlaceHolder("Leave empty for the usual server")
	u.serverEntry.SetText(u.app.Preferences().String("server"))
	u.siteEntry = widget.NewEntry()
	u.siteEntry.SetText(u.app.Preferences().StringWithFallback("site", siteURL))
	save := widget.NewButton("Save", func() {
		u.app.Preferences().SetString("server", strings.TrimSpace(u.serverEntry.Text))
		u.app.Preferences().SetString("site", strings.TrimSpace(u.siteEntry.Text))
		u.appendLog("(saved the website and server addresses)")
	})
	settings := container.NewVBox(
		mutedText("Only change these if you run your own Chicken fAIght server."),
		widget.NewForm(widget.NewFormItem("Website", u.siteEntry), widget.NewFormItem("Server", u.serverEntry)),
		container.NewHBox(mutedText("BILC app "+version), layout.NewSpacer(), save),
	)
	heading := widget.NewLabelWithStyle("Log", fyne.TextAlignLeading, fyne.TextStyle{Bold: true})
	return container.NewVBox(heading, mutedText("Every command this app runs, and its output."), u.logBox, widget.NewAccordion(widget.NewAccordionItem("Settings", settings)))
}

// --- What the window shows -----------------------------------------------------------------

// render shows u.s: finished steps collapse to a ✓ and a summary, the first unfinished step is
// open, and later ones wait.
func (u *ui) render() {
	u.renderSteps()
	u.relayout()
}

// relayout lays the page out again; showing, hiding, or rewording parts changes their heights.
func (u *ui) relayout() {
	for _, c := range []*card{u.tools, u.models, u.pairing} {
		if c != nil {
			c.object.Refresh()
		}
	}
	if u.playCard != nil {
		u.playCard.Refresh()
	}
	if u.content != nil {
		u.content.Refresh()
	}
}

func (u *ui) renderSteps() {
	s := u.s
	if !u.checked {
		for _, c := range []*card{u.tools, u.models, u.pairing} {
			c.set(waiting, "Checking this computer…")
		}
		u.renderPlay(false)
		return
	}
	done := []bool{s.toolsDone(), s.modelsDone(), s.paired}
	current := slices.Index(done, false)
	status := func(i int) stepStatus {
		switch {
		case done[i]:
			return finished
		case i == current:
			return open
		}
		return waiting
	}
	after := func(i int) string { return fmt.Sprintf("Do step %d first.", i) }

	toolsSummary := "Ollama runs AI models on your computer. It's free."
	if done[0] {
		toolsSummary = "Ollama is installed."
	}
	u.tools.set(status(0), toolsSummary)
	u.toolsText.SetText(map[string]string{
		"linux":   "Install Ollama opens a terminal that asks for your password, then installs it. This step ticks itself off when Ollama is ready.",
		"darwin":  "Install Ollama opens its download page. Install it, open Ollama once, and come back; this step ticks itself off.",
		"windows": "Install Ollama opens a window that installs it. This step ticks itself off when it's done.",
	}[runtime.GOOS])
	setShown(u.installOllama, !s.ollama)
	setShown(u.installCLI, !s.bilc)

	modelsSummary := "Pick an AI model to debate for you."
	switch {
	case done[1]:
		modelsSummary = "Offering " + listNames(s.offered) + "."
	case len(s.offered) > 0:
		modelsSummary = "A model you offer isn't downloaded yet. Press Download next to it."
	case status(1) == waiting:
		modelsSummary = after(1)
	}
	u.models.set(status(1), modelsSummary)
	u.renderModels()

	pairSummary := "Link this computer to your Chicken fAIght account."
	switch {
	case done[2]:
		pairSummary = "This computer is connected to your account."
	case status(2) == waiting:
		pairSummary = after(2)
	}
	u.pairing.set(status(2), pairSummary)
	if s.pairNote != "" && !u.busy {
		u.pairing.say(s.pairNote, bad)
	}
	setShown(u.pairForm, !s.paired)
	setShown(u.pairedBox, s.paired)

	u.renderPlay(current == -1)
}

func (u *ui) renderModels() {
	s := u.s
	u.rowActions = nil
	var rows []fyne.CanvasObject
	for _, name := range s.offered {
		label := widget.NewLabelWithStyle(name, fyne.TextAlignLeading, fyne.TextStyle{Bold: true})
		detail := mutedText("Downloaded")
		if size := s.size(name); size != "" {
			detail.SetText("Downloaded · " + size)
		}
		buttons := container.NewHBox()
		if !s.downloaded(name) {
			detail.SetText("Not downloaded yet")
			detail.Importance = widget.DangerImportance
			download := u.rowButton("Download", func() { u.downloadModel(name) })
			download.Importance = widget.HighImportance
			buttons.Add(download)
		}
		buttons.Add(u.rowButton("Remove", func() { u.removeModel(name) }))
		text := container.New(layout.NewCustomPaddedVBoxLayout(-12), label, detail)
		rows = append(rows, container.NewBorder(nil, nil, nil, container.NewCenter(buttons), text))
	}
	if len(rows) > 0 {
		rows = append(rows, widget.NewSeparator())
	}
	u.offeredList.Objects = rows
	u.offeredList.Refresh()

	u.addLabels = map[string]string{}
	var options []string
	for _, choice := range suggestions {
		if !slices.ContainsFunc(s.offered, func(name string) bool { return sameModel(name, choice.name) }) {
			options = append(options, choice.label)
			u.addLabels[choice.label] = choice.name
		}
	}
	for _, m := range s.installed {
		known := slices.ContainsFunc(suggestions, func(c suggestion) bool { return sameModel(c.name, m.name) })
		offered := slices.ContainsFunc(s.offered, func(name string) bool { return sameModel(name, m.name) })
		if !known && !offered {
			label := m.name + "  ·  already downloaded"
			options = append(options, label)
			u.addLabels[label] = m.name
		}
	}
	// Add is the step's main button only until there's a model; then Download (if any) is.
	setShown(u.addHeading, len(s.offered) > 0)
	u.addButton.Importance = widget.MediumImportance
	if len(s.offered) == 0 {
		u.addButton.Importance = widget.HighImportance
	}
	u.addButton.Refresh()
	options = append(options, otherModel)
	u.addChoice.SetOptions(options)
	if !slices.Contains(options, u.addChoice.Selected) {
		u.addChoice.ClearSelected()
	}
	if len(s.offered) == 0 && u.addChoice.Selected == "" {
		u.addChoice.SetSelected(options[0])
	}
	u.setBusy(u.busy)
}

func (u *ui) renderPlay(ready bool) {
	setShown(u.openPlay, ready || u.serving)
	switch {
	case u.serving:
		u.playButton.SetText("Stop")
		u.playButton.Importance = widget.MediumImportance
		u.playButton.Enable()
	case ready:
		u.playButton.SetText("Start")
		u.playButton.Importance = widget.HighImportance
		u.playButton.Enable()
		if u.runErr == "" {
			u.setPlay(faintColor, "Off", "Press Start, then join a debate on the website with Bring your own model.")
		}
	default:
		u.playButton.SetText("Start")
		u.playButton.Importance = widget.HighImportance
		u.playButton.Disable()
		u.setPlay(faintColor, "Off", "Finish the steps above, then press Start here.")
	}
	u.playButton.Refresh()
}

func (u *ui) setPlay(dot color.Color, status, detail string) {
	u.playDot.FillColor = dot
	u.playDot.Refresh()
	u.playStatus.Text = status
	u.playStatus.Refresh()
	u.playDetail.SetText(detail)
	u.relayout()
}

// --- Actions -------------------------------------------------------------------------------

func (u *ui) installOllamaNow() {
	switch runtime.GOOS {
	case "darwin":
		u.openURL("https://ollama.com/download/mac")
		u.tools.say("Ollama's download page opened. Install it and open Ollama once; this step ticks itself off.", info)
	case "windows":
		u.terminal(u.tools, "Install Ollama", "winget install -e --id Ollama.Ollama")
	default:
		u.terminal(u.tools, "Install Ollama", "curl -fsSL https://ollama.com/install.sh | sh")
	}
	u.waitFor(func(s state) bool { return s.ollama })
}

func (u *ui) installBilcNow() {
	if runtime.GOOS == "windows" {
		u.openURL(windowsDownload)
		u.tools.say("Downloading the full BILC app, which includes BILC. Open that one instead of this one.", info)
		return
	}
	u.terminal(u.tools, "Install BILC", installBilc)
	u.waitFor(func(s state) bool { return s.bilc })
}

func (u *ui) terminal(c *card, title, command string) {
	if err := openTerminal(title, command); err != nil {
		c.say("Couldn't open a terminal. Open one yourself and run: "+command, bad)
		return
	}
	u.appendLog("Opened a terminal to run: " + command)
	c.say("A terminal window opened. Type your password if it asks, and wait for it to finish. This step ticks itself off.", info)
}

// waitFor re-checks this computer every few seconds, for ten minutes, until done is true.
func (u *ui) waitFor(done func(state) bool) {
	if u.watching {
		return
	}
	u.watching = true
	go func() {
		defer onUI(func() { u.watching = false })
		for range 200 {
			time.Sleep(3 * time.Second)
			s := u.gather()
			if done(s) {
				onUI(func() { u.apply(s) })
				return
			}
		}
	}()
}

func (u *ui) chosenModel() string {
	if u.addChoice.Selected == otherModel {
		return strings.TrimSpace(u.addOther.Text)
	}
	return u.addLabels[u.addChoice.Selected]
}

func (u *ui) addModel() {
	name := u.chosenModel()
	switch {
	case name == "" && u.addChoice.Selected == otherModel:
		u.models.say("Type the model's name, like mistral:7b. Find names at ollama.com/library.", bad)
		return
	case name == "":
		u.models.say("Choose a model from the list first.", bad)
		return
	case slices.ContainsFunc(u.s.offered, func(offered string) bool { return sameModel(offered, name) }):
		u.models.say(name+" is already on your list.", info)
		return
	case len(u.s.offered) >= maxModels:
		u.models.say("You can offer at most 16 models. Remove one first.", bad)
		return
	}
	needsDownload := !u.s.downloaded(name) || !u.s.ollamaUp
	u.do(u.models, func(ctx context.Context) error {
		if needsDownload {
			if err := u.download(ctx, name); err != nil {
				return err
			}
		}
		if out, err := u.run.run(ctx, u.run.bilc, "model", "add", "--model", name); err != nil {
			return errors.New(friendly(out, "Couldn't add "+name+"."))
		}
		onUI(func() {
			u.models.say("Added "+name+".", good)
			u.addOther.SetText("")
			u.addChoice.ClearSelected()
		})
		u.restartIfPlaying()
		return nil
	})
}

func (u *ui) downloadModel(name string) {
	u.do(u.models, func(ctx context.Context) error {
		if err := u.download(ctx, name); err != nil {
			return err
		}
		onUI(func() { u.models.say("Downloaded "+name+".", good) })
		u.restartIfPlaying()
		return nil
	})
}

// download pulls a model with Ollama, showing its progress on the models card.
func (u *ui) download(ctx context.Context, name string) error {
	if err := u.ensureOllama(ctx); err != nil {
		return err
	}
	onUI(func() {
		u.models.say("Downloading "+name+"… big models take a few minutes.", info)
		u.models.progress.SetValue(0)
		u.models.progress.Show()
		u.models.spinner.Hide()
		u.cancelButton.Show()
	})
	defer onUI(func() {
		u.models.progress.Hide()
		u.cancelButton.Hide()
	})
	var shown time.Time
	out, err := u.run.watch(ctx, func(line string) {
		// Ollama redraws its bar many times a second; a few updates a second is plenty.
		if fraction, words, ok := parsePull(line); ok && (time.Since(shown) > 200*time.Millisecond || fraction == 1) {
			shown = time.Now()
			onUI(func() {
				u.models.progress.SetValue(fraction)
				u.models.say("Downloading "+name+"… "+words, info)
			})
		}
	}, "ollama", "pull", name)
	switch {
	case ctx.Err() != nil:
		return errors.New("Download cancelled.")
	case err != nil:
		return errors.New(friendly(out, "Couldn't download "+name+"."))
	}
	return nil
}

func (u *ui) removeModel(name string) {
	u.do(u.models, func(ctx context.Context) error {
		if out, err := u.run.run(ctx, u.run.bilc, "model", "remove", "--model", name); err != nil {
			return errors.New(friendly(out, "Couldn't remove "+name+"."))
		}
		onUI(func() {
			if u.serving {
				u.models.say("Removed "+name+", here and on the website. It's still downloaded in Ollama.", info)
			} else {
				u.models.say("Removed "+name+". It's still downloaded in Ollama, and it leaves the website when you next press Start.", info)
			}
		})
		u.restartIfPlaying()
		return nil
	})
}

func (u *ui) pair() {
	code := normalizeCode(u.codeEntry.Text)
	if code == "" {
		u.pairing.say("A code is 8 letters and numbers, like ABCD-EFGH. Press Get a code to make one.", bad)
		return
	}
	args := []string{"pair", code}
	if name := strings.TrimSpace(u.nameEntry.Text); name != "" {
		args = append(args, "--name", name)
	}
	if server := u.app.Preferences().String("server"); server != "" {
		args = append(args, "--server", server)
	}
	u.do(u.pairing, func(ctx context.Context) error {
		if out, err := u.run.run(ctx, u.run.bilc, args...); err != nil {
			return errors.New(friendly(out, "Couldn't connect. Get a new code and try again."))
		}
		onUI(func() {
			u.codeEntry.SetText("")
			u.pairing.say("Connected!", good)
		})
		return nil
	})
}

func (u *ui) unpair() {
	dialog.ShowConfirm("Disconnect this computer?",
		"It stops playing for your account. To connect again, you'll need a new code from the website.",
		func(ok bool) {
			if !ok {
				return
			}
			u.restartPlay = false
			u.run.stop()
			u.do(u.pairing, func(ctx context.Context) error {
				if out, err := u.run.run(ctx, u.run.bilc, "unpair"); err != nil {
					return errors.New(friendly(out, "Couldn't disconnect."))
				}
				onUI(func() { u.pairing.say("Disconnected. Remove it from your devices on the website too.", info) })
				return nil
			})
		}, u.window)
}

func (u *ui) togglePlay() {
	if u.serving {
		u.restartPlay = false
		u.setPlay(goldColor, "Stopping…", "")
		u.run.stop()
		return
	}
	u.startPlay()
}

func (u *ui) startPlay() {
	u.serving, u.runErr = true, ""
	u.setPlay(goldColor, "Starting…", "Starting Ollama and connecting to the server.")
	u.renderPlay(true)
	go func() {
		_ = u.run.serve(func(line string) { onUI(func() { u.onRunLine(line) }) })
		onUI(func() {
			u.serving = false
			u.refresh()
			if u.restartPlay {
				u.restartPlay = false
				u.startPlay()
				return
			}
			if u.runErr != "" {
				u.setPlay(accentColor, "Stopped", u.runErr)
			}
			u.render()
			if u.stopped != nil {
				u.stopped()
			}
		})
	}()
}

// restartIfPlaying restarts `bilc run` so the server hears about changed models.
func (u *ui) restartIfPlaying() {
	onUI(func() {
		if u.serving {
			u.restartPlay = true
			u.setPlay(goldColor, "Restarting…", "Updating your models on the server.")
			u.run.stop()
		}
	})
}

// onRunLine turns `bilc run` output into the Play panel's status.
func (u *ui) onRunLine(line string) {
	waiting := "Ready for debates. On the website, open Play, choose Bring your own model, pick a model, and press Find match. Keep this window open."
	switch {
	case strings.HasPrefix(line, "Connected to server"):
		u.setPlay(winColor, "Online", waiting)
	case strings.HasPrefix(line, "Disconnected from server"):
		u.setPlay(goldColor, "Reconnecting…", "Lost the connection to the server. Trying again by itself.")
	case strings.HasPrefix(line, "Match started"):
		u.setPlay(accentInk, "In a debate", "Your model is arguing. Watch it on the website.")
	case strings.HasPrefix(line, "Turn failed"):
		u.setPlay(accentInk, "In a debate", "Your model couldn't answer that turn, so this debate may be forfeited.")
	case strings.HasPrefix(line, "Match finished"), strings.HasPrefix(line, "Your model forfeited"):
		u.setPlay(winColor, "Online", "That debate is over; see the result on the website. "+waiting)
	case strings.HasPrefix(line, "Stopped offering "):
		// Removed on the website: bilc already took it out of its config.
		name, _, _ := strings.Cut(strings.TrimPrefix(line, "Stopped offering "), ": ")
		u.models.say(name+" was removed on the website. It's still downloaded; Add it again to offer it.", info)
		u.refresh()
	case strings.HasPrefix(line, "BILC ") && strings.Contains(line, " is available"):
		u.update.Show()
		u.relayout()
	case strings.HasPrefix(line, "bilc: "):
		u.runErr = friendly(line, "BILC stopped.")
	}
}

// --- Helpers -------------------------------------------------------------------------------

// do runs one action at a time off the UI thread, with a spinner on its card and its error (if
// any) said there, then re-checks this computer.
func (u *ui) do(c *card, action func(context.Context) error) {
	if u.busy {
		return
	}
	if u.run.bilc == "" {
		u.tools.say("BILC isn't installed yet. Press Install BILC first.", bad)
		return
	}
	ctx, cancel := context.WithCancel(context.Background())
	u.cancel = cancel
	u.setBusy(true)
	c.say("", info)
	c.spinner.Show()
	c.spinner.Start()
	go func() {
		err := action(ctx)
		cancel()
		onUI(func() {
			c.spinner.Stop()
			c.spinner.Hide()
			u.setBusy(false)
			if err != nil {
				c.say(err.Error(), bad)
			}
		})
		u.refresh()
	}()
}

func (u *ui) setBusy(busy bool) {
	u.busy = busy
	for _, button := range slices.Concat(u.actions, u.rowActions) {
		if busy {
			button.Disable()
		} else {
			button.Enable()
		}
	}
}

func (u *ui) button(label string, tapped func()) *widget.Button {
	button := widget.NewButton(label, tapped)
	u.actions = append(u.actions, button)
	return button
}

func (u *ui) rowButton(label string, tapped func()) *widget.Button {
	button := widget.NewButton(label, tapped)
	button.Importance = widget.LowImportance
	u.rowActions = append(u.rowActions, button)
	return button
}

// ensureOllama starts `ollama serve` if Ollama is installed but not running; it stops with the app.
func (u *ui) ensureOllama(ctx context.Context) error {
	if _, err := exec.LookPath("ollama"); err != nil {
		return errors.New("Install Ollama first (step 1).")
	}
	if _, err := u.run.quiet(ctx, "ollama", "list"); err == nil {
		return nil
	}
	u.appendLog("$ ollama serve   (Ollama wasn't running; it stops when you close this app)")
	cmd := exec.Command("ollama", "serve")
	hideWindow(cmd)
	if err := cmd.Start(); err != nil {
		return errors.New("Couldn't start Ollama. Open the Ollama app, then try again.")
	}
	u.ollamaOwned = cmd
	for range 20 {
		time.Sleep(500 * time.Millisecond)
		if _, err := u.run.quiet(ctx, "ollama", "list"); err == nil {
			return nil
		}
	}
	return errors.New("Ollama didn't start. Open the Ollama app, then try again.")
}

func (u *ui) openSite(path string) {
	base := strings.TrimRight(u.app.Preferences().StringWithFallback("site", siteURL), "/")
	u.openURL(base + path)
}

func (u *ui) openURL(raw string) {
	parsed, err := url.Parse(raw)
	if err == nil {
		err = u.app.OpenURL(parsed)
	}
	u.appendLog("Opening " + raw)
	if err != nil {
		dialog.ShowInformation("Open this in your browser", raw, u.window)
	}
}

// refresh re-reads this computer in the background and shows it in two goes: what's on this
// computer right away, then whether it's paired, which asks the server and can take longer.
func (u *ui) refresh() {
	u.refreshing.Add(1)
	go func() {
		defer u.refreshing.Done()
		local := u.gatherLocal()
		onUI(func() {
			if u.checked { // keep the last known pairing until the server answers
				local.paired, local.pairNote = u.s.paired, u.s.pairNote
				u.apply(local)
			}
		})
		paired, note := u.gatherPairing()
		onUI(func() {
			local.paired, local.pairNote = paired, note
			u.apply(local)
		})
	}()
}

func (u *ui) apply(s state) {
	u.s, u.checked = s, true
	if u.serving && s.bilc && len(s.offered) == 0 {
		// Every model was removed (here or on the website): nothing left to play.
		u.restartPlay = false
		u.runErr = "No models left to offer. Add one in step 2, then press Start."
		u.run.stop()
	}
	u.render()
}

func (u *ui) gather() state {
	s := u.gatherLocal()
	s.paired, s.pairNote = u.gatherPairing()
	return s
}

// gatherLocal reads what's on this computer: Ollama, its models, and what BILC offers.
func (u *ui) gatherLocal() state {
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	var s state
	if _, err := exec.LookPath("ollama"); err == nil {
		s.ollama = true
		if out, err := u.run.quiet(ctx, "ollama", "list"); err == nil {
			s.ollamaUp, s.installed = true, parseOllama(out)
		}
	}
	if u.run.bilc == "" {
		u.run.bilc = findBilc()
	}
	if u.run.bilc != "" {
		s.bilc = true
		if out, err := u.run.quiet(ctx, u.run.bilc, "model", "list"); err == nil {
			s.offered = parseModelList(out)
		}
	}
	return s
}

// gatherPairing asks `bilc status`, which checks with the server, whether this computer is paired.
func (u *ui) gatherPairing() (bool, string) {
	if u.run.bilc == "" {
		return false, ""
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	out, _ := u.run.quiet(ctx, u.run.bilc, "status")
	return parseStatus(out)
}

// appendLog adds a line to the log. A download's progress redraws replace each other, as in a
// terminal, and the log is redrawn at most a few times a second, and only while it's shown.
func (u *ui) appendLog(line string) {
	u.logMu.Lock()
	defer u.logMu.Unlock()
	if n := len(u.logLines); n > 0 && isProgress(line) && isProgress(u.logLines[n-1]) {
		u.logLines[n-1] = line
	} else {
		u.logLines = append(u.logLines, line)
	}
	if len(u.logLines) > maxLogLines {
		u.logLines = u.logLines[len(u.logLines)-maxLogLines:]
	}
	if !u.logQueued {
		u.logQueued = true
		time.AfterFunc(200*time.Millisecond, func() { onUI(u.flushLog) })
	}
}

// flushLog shows the log's latest lines if it's open; on the UI thread.
func (u *ui) flushLog() {
	u.logMu.Lock()
	u.logQueued = false
	text := strings.Join(u.logLines, "\n")
	u.logMu.Unlock()
	if u.logText == nil || !u.logShowing {
		return
	}
	u.logText.SetText(text)
	u.logPane.ScrollToBottom()
}

func isProgress(line string) bool {
	_, _, ok := parsePull(line)
	return ok
}

// quit stops `bilc run` (so it disconnects cleanly), any download, and any Ollama this app started.
func (u *ui) quit() {
	u.restartPlay = false
	u.run.stop()
	if u.cancel != nil {
		u.cancel()
	}
	if u.ollamaOwned != nil && u.ollamaOwned.Process != nil {
		interrupt(u.ollamaOwned.Process)
	}
	go func() {
		time.Sleep(700 * time.Millisecond)
		onUI(u.app.Quit)
	}()
}

func listNames(names []string) string {
	switch len(names) {
	case 1:
		return names[0]
	case 2:
		return names[0] + " and " + names[1]
	}
	return fmt.Sprintf("%s, %s, and %d more", names[0], names[1], len(names)-2)
}

func setShown(object fyne.CanvasObject, shown bool) {
	if shown {
		object.Show()
	} else {
		object.Hide()
	}
}

// --- Look ----------------------------------------------------------------------------------

func mutedText(text string) *widget.Label {
	label := widget.NewLabel(text)
	label.Wrapping = fyne.TextWrapWord
	label.Importance = widget.LowImportance
	return label
}

// faintLabel is a short muted label that doesn't wrap, for beside an input.
func faintLabel(text string) *widget.Label {
	label := widget.NewLabel(text)
	label.Importance = widget.LowImportance
	return label
}

func rounded(fill color.Color) *canvas.Rectangle {
	rect := canvas.NewRectangle(fill)
	rect.CornerRadius = 12
	return rect
}

type stepStatus int

const (
	waiting stepStatus = iota
	open
	finished
)

// card is one numbered step. Open, it shows its controls; finished, a ✓ and a summary, with
// Change to reopen it; waiting, it's dimmed until the steps before it are done.
type card struct {
	bg               *canvas.Rectangle
	badgeBg          *canvas.Circle
	number           *canvas.Text
	tick             *widget.Icon
	title            *canvas.Text
	summary, message *widget.Label
	progress         *widget.ProgressBar
	progressEnd      *fyne.Container // beside the progress bar, e.g. Cancel
	spinner          *widget.ProgressBarInfinite
	body             fyne.CanvasObject
	change           *widget.Button
	object           fyne.CanvasObject
	status           stepStatus
	reopened, fixed  bool
	relayout         func()
}

func newCard(number int, title string, body fyne.CanvasObject, onToggle, relayout func()) *card {
	c := &card{body: body, status: -1, relayout: relayout}
	c.badgeBg = canvas.NewCircle(raisedColor)
	c.number = canvas.NewText(fmt.Sprint(number), inkColor)
	c.number.TextSize, c.number.TextStyle = 14, fyne.TextStyle{Bold: true}
	c.tick = widget.NewIcon(theme.NewColoredResource(theme.ConfirmIcon(), theme.ColorNameBackground))
	badge := container.NewGridWrap(fyne.NewSize(30, 30),
		container.NewStack(c.badgeBg, container.NewCenter(c.number), container.NewPadded(c.tick)))
	c.title = canvas.NewText(title, inkColor)
	c.title.TextSize, c.title.TextStyle = 16, fyne.TextStyle{Bold: true}
	c.summary = mutedText("")
	c.message = widget.NewLabel("")
	c.message.Wrapping = fyne.TextWrapWord
	c.message.Hide()
	c.progress = widget.NewProgressBar()
	c.progress.Hide()
	c.progressEnd = container.NewHBox()
	c.spinner = widget.NewProgressBarInfinite()
	c.spinner.Stop()
	c.spinner.Hide()
	c.change = widget.NewButton("Change", func() {
		c.reopened = !c.reopened
		onToggle()
	})
	c.change.Importance = widget.LowImportance
	c.bg = canvas.NewRectangle(surfaceColor)
	c.bg.CornerRadius, c.bg.StrokeColor, c.bg.StrokeWidth = 14, lineColor, 1
	inner := container.NewBorder(nil, nil, container.NewVBox(badge), container.NewVBox(c.change),
		container.NewVBox(c.title, c.summary, body, container.NewBorder(nil, nil, nil, c.progressEnd, c.progress), c.spinner, c.message))
	c.object = container.NewStack(c.bg, container.NewPadded(container.NewPadded(inner)))
	return c
}

func (c *card) set(status stepStatus, summary string) {
	if status != c.status {
		c.message.Hide() // a message belongs to the step as it was
	}
	c.status = status
	c.summary.SetText(summary)
	if status != finished {
		c.reopened = false
	}
	c.number.Color, c.title.Color = inkColor, inkColor
	c.bg.StrokeColor = lineColor
	switch status {
	case finished:
		c.badgeBg.FillColor = winColor
		c.number.Hide()
		c.tick.Show()
	case open:
		c.badgeBg.FillColor = accentColor
		c.bg.StrokeColor = color.NRGBA{R: 0xd4, G: 0x2e, B: 0x3d, A: 0x99}
		c.number.Show()
		c.tick.Hide()
	default:
		c.badgeBg.FillColor = raisedColor
		c.number.Color, c.title.Color = faintColor, faintColor
		c.number.Show()
		c.tick.Hide()
	}
	setShown(c.body, status == open || c.reopened)
	setShown(c.change, status == finished && !c.fixed)
	if c.reopened {
		c.change.SetText("Done")
	} else {
		c.change.SetText("Change")
	}
	if status == waiting {
		c.message.Hide()
	}
	c.badgeBg.Refresh()
	c.number.Refresh()
	c.title.Refresh()
	c.bg.Refresh()
}

// say shows one message on the card (empty hides it): info, good news, or a problem.
func (c *card) say(text string, kind note) {
	c.message.SetText(text)
	c.message.Importance = map[note]widget.Importance{info: widget.MediumImportance, good: widget.SuccessImportance, bad: widget.DangerImportance}[kind]
	setShown(c.message, text != "")
	c.message.Refresh()
	if c.relayout != nil {
		c.relayout()
	}
}
