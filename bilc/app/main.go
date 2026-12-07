// Command bilc-app is a small window over the bilc CLI (BILC.md, "Desktop app"): buttons that run
// the setup commands (install Ollama, pull and offer models, pair, run) and show what they print.
package main

import (
	"context"
	_ "embed"
	"fmt"
	"image/color"
	"net/url"
	"os"
	"os/exec"
	"runtime"
	"slices"
	"strings"
	"sync"
	"time"

	"fyne.io/fyne/v2"
	"fyne.io/fyne/v2/app"
	"fyne.io/fyne/v2/canvas"
	"fyne.io/fyne/v2/container"
	"fyne.io/fyne/v2/layout"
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
	maxLogLines     = 400
)

// Small models that debate well on an ordinary laptop.
var suggestedModels = []string{"llama3.2:3b", "qwen3:1.7b", "gemma3:4b", "llama3.1:8b"}

type ui struct {
	app    fyne.App
	window fyne.Window
	run    *runner

	logMu    sync.Mutex
	logLines []string
	logText  *widget.Label
	logPane  *container.Scroll

	ollamaState, bilcState, offeredState, pairState, playState *widget.Label
	modelEntry                                                 *widget.SelectEntry
	offered                                                    *widget.Select
	codeEntry, nameEntry, serverEntry, siteEntry               *widget.Entry
	playButton                                                 *widget.Button
	actions                                                    []*widget.Button

	busy        bool
	serving     bool
	ollamaOwned *exec.Cmd
}

func main() {
	extendPath()
	a := app.NewWithID("com.chickenfaight.bilc")
	a.Settings().SetTheme(appTheme{})
	logo := fyne.NewStaticResource("logo.svg", logoSVG)
	a.SetIcon(logo)
	w := a.NewWindow("BILC · Chicken fAIght")
	u := &ui{app: a, window: w}
	u.run = &runner{log: u.appendLog, bilc: findBilc()}
	w.SetContent(u.build(logo))
	w.Resize(fyne.NewSize(560, 820))
	w.SetCloseIntercept(u.quit)
	go u.refresh()
	w.ShowAndRun()
}

func (u *ui) build(logo fyne.Resource) fyne.CanvasObject {
	icon := canvas.NewImageFromResource(logo)
	icon.FillMode = canvas.ImageFillContain
	icon.SetMinSize(fyne.NewSize(52, 52))
	title := canvas.NewText("BILC", inkColor)
	title.TextSize, title.TextStyle = 24, fyne.TextStyle{Bold: true}
	tagline := mutedText("Your own model, in the BYOM arena. Each button runs a command; the log below shows it.")
	header := container.NewBorder(nil, nil, icon, nil, container.NewVBox(title, tagline))

	u.ollamaState, u.bilcState, u.offeredState = widget.NewLabel(""), widget.NewLabel(""), widget.NewLabel("")
	u.pairState, u.playState = widget.NewLabel(""), widget.NewLabel("Not running.")
	for _, label := range []*widget.Label{u.ollamaState, u.bilcState, u.offeredState, u.pairState, u.playState} {
		label.Wrapping = fyne.TextWrapWord
	}

	installOllama := u.button("Install Ollama", u.installOllama)
	installBilcButton := u.button("Install BILC", u.installBilc)
	if len(bundledBilc) > 0 {
		installBilcButton.Hide() // this build carries bilc itself
	}
	setup := step(1, "Get the tools", "Ollama runs models on this computer; BILC connects them to the game.",
		container.NewVBox(u.ollamaState, u.bilcState, container.NewHBox(installOllama, installBilcButton)))

	u.modelEntry = widget.NewSelectEntry(suggestedModels)
	u.modelEntry.SetText(suggestedModels[0])
	download := u.button("Download", u.pullModel)
	offer := u.button("Offer in the arena", u.offerModel)
	offer.Importance = widget.HighImportance
	u.offered = widget.NewSelect(nil, nil)
	u.offered.PlaceHolder = "Offered models"
	remove := u.button("Stop offering", u.removeModel)
	models := step(2, "Pick your models", "Download a model, then offer it. Offer several and pick one each time you play.",
		container.NewVBox(
			container.NewBorder(nil, nil, nil, container.NewHBox(download, offer), u.modelEntry),
			u.offeredState,
			container.NewBorder(nil, nil, nil, remove, u.offered),
		))

	u.codeEntry = widget.NewEntry()
	u.codeEntry.SetPlaceHolder("ABCD-EFGH")
	host, _ := os.Hostname()
	u.nameEntry = widget.NewEntry()
	u.nameEntry.SetText(host)
	u.nameEntry.SetPlaceHolder("Device name")
	getCode := u.button("Get a code", func() { u.openSite("/bilc") })
	pair := u.button("Pair", u.pair)
	pair.Importance = widget.HighImportance
	unpair := u.button("Unpair", u.unpair)
	pairing := step(3, "Pair this computer", "Get a code on the website's Local models page, paste it here, and pair. Codes last 10 minutes.",
		container.NewVBox(
			u.pairState,
			container.NewBorder(nil, nil, getCode, pair, u.codeEntry),
			container.NewBorder(nil, nil, mutedText("Name"), unpair, u.nameEntry),
		))

	u.playButton = widget.NewButton("Start playing", u.togglePlay)
	u.playButton.Importance = widget.HighImportance
	customize := widget.NewButton("Name your chickens", func() { u.openSite("/bilc") })
	play := step(4, "Play", "Keep this running, then choose Bring your own model on the website's Play page.",
		container.NewVBox(u.playState, container.NewHBox(u.playButton, customize)))

	u.serverEntry = widget.NewEntry()
	u.serverEntry.SetPlaceHolder("bilc's default server")
	u.serverEntry.SetText(u.app.Preferences().String("server"))
	u.siteEntry = widget.NewEntry()
	u.siteEntry.SetText(u.app.Preferences().StringWithFallback("site", siteURL))
	save := widget.NewButton("Save", func() {
		u.app.Preferences().SetString("server", strings.TrimSpace(u.serverEntry.Text))
		u.app.Preferences().SetString("site", strings.TrimSpace(u.siteEntry.Text))
		u.appendLog("(saved addresses)")
	})
	advanced := widget.NewAccordion(widget.NewAccordionItem("Advanced", container.NewVBox(
		widget.NewForm(widget.NewFormItem("Server", u.serverEntry), widget.NewFormItem("Website", u.siteEntry)),
		mutedText("Server is only used when pairing. Leave it empty for the server bilc was built for."),
		container.NewHBox(layout.NewSpacer(), save),
	)))

	u.logText = widget.NewLabelWithStyle("", fyne.TextAlignLeading, fyne.TextStyle{Monospace: true})
	u.logText.Wrapping = fyne.TextWrapBreak
	u.logPane = container.NewVScroll(u.logText)
	u.logPane.SetMinSize(fyne.NewSize(0, 160))
	logBox := container.NewStack(rounded(insetColor), container.NewPadded(u.logPane))

	steps := container.NewVScroll(container.NewPadded(container.NewVBox(header, setup, models, pairing, play, advanced)))
	split := container.NewVSplit(steps, container.NewBorder(mutedText("Log"), nil, nil, nil, logBox))
	split.Offset = 0.74
	return container.NewPadded(split)
}

// --- Actions -------------------------------------------------------------------------------

func (u *ui) installOllama() {
	switch runtime.GOOS {
	case "darwin":
		u.appendLog("Opening Ollama's download page. Install it, open it once, then come back.")
		u.openURL("https://ollama.com/download/mac")
	case "windows":
		u.terminal("Install Ollama", "winget install -e --id Ollama.Ollama")
	default:
		u.terminal("Install Ollama", "curl -fsSL https://ollama.com/install.sh | sh")
	}
}

func (u *ui) installBilc() {
	if runtime.GOOS == "windows" {
		u.appendLog("Downloading the BILC app, which carries bilc inside it. Open the new one instead of this one.")
		u.openURL(windowsDownload)
		return
	}
	u.terminal("Install BILC", installBilc)
}

func (u *ui) terminal(title, command string) {
	u.appendLog("Opening a terminal to run: " + command)
	u.appendLog("It may ask for your password. Come back here when it's done.")
	if err := openTerminal(title, command); err != nil {
		u.appendLog("Couldn't open a terminal (" + err.Error() + "). Run that command yourself.")
		return
	}
	// Check again once the installer has had a moment.
	go func() {
		time.Sleep(20 * time.Second)
		u.refresh()
	}()
}

func (u *ui) pullModel() {
	name := strings.TrimSpace(u.modelEntry.Text)
	if name == "" {
		u.appendLog("Type or pick a model name first.")
		return
	}
	u.do(func(ctx context.Context) {
		if !u.ensureOllama(ctx) {
			return
		}
		u.appendLog("Downloading " + name + ". Big models take a few minutes.")
		if _, err := u.run.run(ctx, "ollama", "pull", name); err == nil {
			u.appendLog("Downloaded. Now press Offer in the arena.")
		}
	})
}

func (u *ui) offerModel() {
	name := strings.TrimSpace(u.modelEntry.Text)
	if name == "" || !u.needBilc() {
		return
	}
	u.do(func(ctx context.Context) {
		if _, err := u.run.run(ctx, u.run.bilc, "model", "add", "--model", name); err == nil && u.serving {
			u.appendLog("Stop and start playing again to offer it.")
		}
	})
}

func (u *ui) removeModel() {
	if u.offered.Selected == "" || !u.needBilc() {
		u.appendLog("Pick an offered model to stop offering.")
		return
	}
	name := u.offered.Selected
	u.do(func(ctx context.Context) { _, _ = u.run.run(ctx, u.run.bilc, "model", "remove", "--model", name) })
}

func (u *ui) pair() {
	code := strings.TrimSpace(u.codeEntry.Text)
	if code == "" {
		u.appendLog("Paste a pairing code first. Get a code opens the page that makes one.")
		return
	}
	if !u.needBilc() {
		return
	}
	args := []string{"pair", code}
	if name := strings.TrimSpace(u.nameEntry.Text); name != "" {
		args = append(args, "--name", name)
	}
	if server := u.app.Preferences().String("server"); server != "" {
		args = append(args, "--server", server)
	}
	u.do(func(ctx context.Context) {
		if _, err := u.run.run(ctx, u.run.bilc, args...); err == nil {
			fyne.Do(func() { u.codeEntry.SetText("") })
		}
	})
}

func (u *ui) unpair() {
	if !u.needBilc() {
		return
	}
	u.do(func(ctx context.Context) { _, _ = u.run.run(ctx, u.run.bilc, "unpair") })
}

func (u *ui) togglePlay() {
	if u.serving {
		u.appendLog("Stopping…")
		u.run.stop()
		return
	}
	if !u.needBilc() {
		return
	}
	u.serving = true
	u.playButton.SetText("Stop")
	u.playState.SetText("Playing. Waiting for debates; keep this window open.")
	go func() {
		_ = u.run.serve()
		fyne.Do(func() {
			u.serving = false
			u.playButton.SetText("Start playing")
			u.playState.SetText("Not running.")
		})
		u.refresh()
	}()
}

// --- Helpers -------------------------------------------------------------------------------

// do runs a command-line action off the UI thread, one at a time, then refreshes the status.
func (u *ui) do(action func(context.Context)) {
	if u.busy {
		u.appendLog("Wait for the current command to finish.")
		return
	}
	u.setBusy(true)
	go func() {
		defer func() {
			fyne.Do(func() { u.setBusy(false) })
			u.refresh()
		}()
		action(context.Background())
	}()
}

func (u *ui) setBusy(busy bool) {
	u.busy = busy
	for _, button := range u.actions {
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

func (u *ui) needBilc() bool {
	if u.run.bilc == "" {
		u.run.bilc = findBilc()
	}
	if u.run.bilc == "" {
		u.appendLog("BILC isn't installed yet. Press Install BILC first.")
		return false
	}
	return true
}

// ensureOllama starts `ollama serve` if Ollama is installed but not running; it stops with the app.
func (u *ui) ensureOllama(ctx context.Context) bool {
	if _, err := exec.LookPath("ollama"); err != nil {
		u.appendLog("Ollama isn't installed yet. Press Install Ollama first.")
		return false
	}
	if _, err := u.run.quiet(ctx, "ollama", "list"); err == nil {
		return true
	}
	u.appendLog("$ ollama serve   (Ollama wasn't running; it stops when you close this app)")
	cmd := exec.Command("ollama", "serve")
	hideWindow(cmd)
	if err := cmd.Start(); err != nil {
		u.appendLog("(failed: " + err.Error() + ")")
		return false
	}
	u.ollamaOwned = cmd
	for range 20 {
		time.Sleep(500 * time.Millisecond)
		if _, err := u.run.quiet(ctx, "ollama", "list"); err == nil {
			return true
		}
	}
	u.appendLog("Ollama didn't start. Open it yourself, then try again.")
	return false
}

func (u *ui) openSite(path string) {
	base := strings.TrimRight(u.app.Preferences().StringWithFallback("site", siteURL), "/")
	u.openURL(base + path)
}

func (u *ui) openURL(raw string) {
	parsed, err := url.Parse(raw)
	if err != nil {
		u.appendLog("Bad address: " + raw)
		return
	}
	u.appendLog("Opening " + raw)
	if err := u.app.OpenURL(parsed); err != nil {
		u.appendLog("Couldn't open it (" + err.Error() + "). Open it in your browser.")
	}
}

// refresh re-reads what's installed, offered, and paired; safe from any goroutine.
func (u *ui) refresh() {
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	ollama := "Ollama: not installed."
	var installed []string
	if _, err := exec.LookPath("ollama"); err == nil {
		ollama = "Ollama: installed."
		if out, err := u.run.quiet(ctx, "ollama", "list"); err == nil {
			installed = parseOllamaList(out)
			ollama = fmt.Sprintf("Ollama: installed, %d model(s) downloaded.", len(installed))
		}
	}
	bilcState, pairState, offeredState := "BILC: not installed.", "Install BILC first.", ""
	var offered []string
	if u.run.bilc == "" {
		u.run.bilc = findBilc()
	}
	if u.run.bilc != "" {
		bilcState = "BILC: " + u.run.bilc
		if out, err := u.run.quiet(ctx, u.run.bilc, "model", "list"); err == nil {
			offered = parseModelList(out)
		}
		pairState = "Checking pairing…"
		if out, err := u.run.quiet(ctx, u.run.bilc, "status"); err == nil || out != "" {
			pairState = parsePaired(out)
		}
	}
	if len(offered) == 0 {
		offeredState = "Not offering any models yet."
	} else {
		offeredState = "Offering: " + strings.Join(offered, ", ")
	}
	options := slices.Clone(installed)
	for _, name := range suggestedModels {
		if !slices.Contains(options, name) {
			options = append(options, name)
		}
	}
	fyne.Do(func() {
		u.ollamaState.SetText(ollama)
		u.bilcState.SetText(bilcState)
		u.pairState.SetText(pairState)
		u.offeredState.SetText(offeredState)
		u.modelEntry.SetOptions(options)
		u.offered.SetOptions(offered)
		if !slices.Contains(offered, u.offered.Selected) {
			u.offered.ClearSelected()
		}
	})
}

func (u *ui) appendLog(line string) {
	u.logMu.Lock()
	u.logLines = append(u.logLines, line)
	if len(u.logLines) > maxLogLines {
		u.logLines = u.logLines[len(u.logLines)-maxLogLines:]
	}
	text := strings.Join(u.logLines, "\n")
	u.logMu.Unlock()
	fyne.Do(func() {
		if u.logText != nil {
			u.logText.SetText(text)
			u.logPane.ScrollToBottom()
		}
	})
}

// quit stops `bilc run` (so it disconnects cleanly) and any Ollama this app started.
func (u *ui) quit() {
	u.run.stop()
	if u.ollamaOwned != nil && u.ollamaOwned.Process != nil {
		interrupt(u.ollamaOwned.Process)
	}
	go func() {
		time.Sleep(700 * time.Millisecond)
		fyne.Do(u.app.Quit)
	}()
}

// --- Output parsing ------------------------------------------------------------------------

// parseOllamaList reads model names from `ollama list` (a header, then NAME first on each row).
func parseOllamaList(out string) []string {
	var names []string
	for i, line := range strings.Split(strings.TrimSpace(out), "\n") {
		fields := strings.Fields(line)
		if i == 0 || len(fields) == 0 {
			continue
		}
		names = append(names, fields[0])
	}
	return names
}

// parseModelList reads `bilc model list`: one name per line, the default marked "(default)".
func parseModelList(out string) []string {
	var names []string
	for _, line := range strings.Split(strings.TrimSpace(out), "\n") {
		line = strings.TrimSpace(strings.TrimSuffix(strings.TrimSpace(line), "(default)"))
		if line != "" && !strings.HasPrefix(line, "No models yet") {
			names = append(names, line)
		}
	}
	return names
}

// parsePaired summarizes the "Paired:" line of `bilc status`.
func parsePaired(out string) string {
	for _, line := range strings.Split(out, "\n") {
		if rest, ok := strings.CutPrefix(line, "Paired:"); ok {
			rest = strings.TrimSpace(rest)
			if strings.HasPrefix(rest, "yes") {
				return "Paired. " + strings.TrimPrefix(strings.TrimPrefix(rest, "yes"), " ")
			}
			return "Not paired yet."
		}
	}
	return "Not paired yet."
}

// --- Look ----------------------------------------------------------------------------------

func mutedText(text string) *widget.Label {
	label := widget.NewLabel(text)
	label.Wrapping = fyne.TextWrapWord
	label.Importance = widget.LowImportance
	return label
}

func rounded(fill color.Color) *canvas.Rectangle {
	rect := canvas.NewRectangle(fill)
	rect.CornerRadius = 12
	return rect
}

// step is one numbered card, like the website's numbered setup steps.
func step(number int, title, body string, content fyne.CanvasObject) fyne.CanvasObject {
	digit := canvas.NewText(fmt.Sprint(number), accentInk)
	digit.TextSize, digit.TextStyle = 28, fyne.TextStyle{Bold: true}
	heading := canvas.NewText(title, inkColor)
	heading.TextSize, heading.TextStyle = 16, fyne.TextStyle{Bold: true}
	card := canvas.NewRectangle(surfaceColor)
	card.CornerRadius, card.StrokeColor, card.StrokeWidth = 14, lineColor, 1
	inner := container.NewBorder(nil, nil, container.NewVBox(digit), nil, container.NewVBox(heading, mutedText(body), content))
	return container.NewStack(card, container.NewPadded(container.NewPadded(inner)))
}

var _ = version
