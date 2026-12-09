package main

import (
	"image/png"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"fyne.io/fyne/v2"
	"fyne.io/fyne/v2/test"
)

// The test driver runs fyne.Do inline on the calling goroutine; serialize it as the real app's
// main thread would.
func TestMain(m *testing.M) {
	var mu sync.Mutex
	onUI = func(f func()) {
		mu.Lock()
		defer mu.Unlock()
		f()
	}
	os.Exit(m.Run())
}

func TestParseOllamaList(t *testing.T) {
	out := "NAME              ID              SIZE      MODIFIED\nllama3.2:3b       a80c4f17acd5    2.0 GB    2 days ago\nqwen3:1.7b        8f68893c685c    1.4 GB    5 minutes ago\n"
	if got := parseOllamaList(out); !slices.Equal(got, []string{"llama3.2:3b", "qwen3:1.7b"}) {
		t.Fatalf("got %v", got)
	}
	if got := parseOllamaList("NAME ID SIZE MODIFIED\n"); len(got) != 0 {
		t.Fatalf("got %v", got)
	}
}

func TestParseModelList(t *testing.T) {
	if got := parseModelList("llama3.2:3b (default)\nqwen3:1.7b\n"); !slices.Equal(got, []string{"llama3.2:3b", "qwen3:1.7b"}) {
		t.Fatalf("got %v", got)
	}
	if got := parseModelList("No models yet; run bilc model set --model <name>.\n"); len(got) != 0 {
		t.Fatalf("got %v", got)
	}
}

func TestParseStatus(t *testing.T) {
	cases := map[string]struct {
		paired bool
		noted  bool
	}{
		"Paired:  yes (server accepts this device)\n":      {true, false},
		"Paired:  yes (not checked; server unreachable)\n": {true, true},
		"Paired:  no; the server no longer accepts this\n": {false, true},
		"Paired:  no (run bilc pair <code>)\n":             {false, false},
		"Server:  unreachable\n":                           {false, false},
	}
	for out, want := range cases {
		paired, note := parseStatus(out)
		if paired != want.paired || (note != "") != want.noted {
			t.Errorf("parseStatus(%q) = %v, %q", out, paired, note)
		}
	}
}

func TestParseOllamaSizes(t *testing.T) {
	got := parseOllama("NAME          ID            SIZE      MODIFIED\nllama3.2:3b   a80c4f17acd5  2.0 GB    2 days ago\n")
	if len(got) != 1 || got[0] != (ollamaModel{"llama3.2:3b", "2.0 GB"}) {
		t.Fatalf("got %v", got)
	}
}

func TestModelsAreDoneOnlyWhenEveryOfferedOneIsDownloaded(t *testing.T) {
	s := state{ollamaUp: true, installed: []ollamaModel{{"llama3.2:3b", "2.0 GB"}, {"mistral:latest", "4.1 GB"}}}
	if s.modelsDone() {
		t.Fatal("nothing offered yet")
	}
	s.offered = []string{"llama3.2:3b", "mistral"}
	if !s.modelsDone() || s.size("mistral") != "4.1 GB" {
		t.Fatal("mistral is mistral:latest")
	}
	s.offered = append(s.offered, "qwen3:1.7b")
	if s.modelsDone() {
		t.Fatal("qwen3 isn't downloaded")
	}
	s.ollamaUp = false // Ollama not answering: don't claim anything is missing
	if !s.modelsDone() {
		t.Fatal("unknown downloads shouldn't block")
	}
}

func TestNormalizeCode(t *testing.T) {
	for in, want := range map[string]string{
		"abcd-efgh": "ABCD-EFGH", " ABCD EFGH\n": "ABCD-EFGH", "ABCDEFGH": "ABCD-EFGH",
		"ABCD-EFG": "", "ABCD-EFGHI": "", "ABCD-ÉFGH": "", "bilc pair ABCD-EFGH": "",
	} {
		if got := normalizeCode(in); got != want {
			t.Errorf("normalizeCode(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestParsePull(t *testing.T) {
	fraction, words, ok := parsePull("pulling dde5aa3fc5ff:  45% ▕████████          ▏ 908 MB/2.0 GB   22 MB/s     52s")
	if !ok || fraction != 0.45 || words != "45% · 908 MB of 2.0 GB" {
		t.Fatalf("%v %q %v", fraction, words, ok)
	}
	if _, _, ok := parsePull("verifying sha256 digest"); ok {
		t.Fatal("not progress")
	}
}

func TestFriendlyErrors(t *testing.T) {
	cases := map[string]string{
		"bilc: pairing failed: That pairing code is wrong, used, or expired. Get a new one from the BILC page.": "That code didn't work",
		"bilc: pairing failed: reach server: dial tcp 127.0.0.1:8000: connect: connection refused":              "Couldn't reach",
		"pulling manifest\nError: pull model manifest: file does not exist":                                     "no model by that name",
		"bilc: something odd happened.": "Something odd happened.",
		"no recognizable line":          "fallback",
	}
	for out, want := range cases {
		if got := friendly(out, "fallback"); !strings.Contains(got, want) {
			t.Errorf("friendly(%q) = %q, want it to contain %q", out, got, want)
		}
	}
}

func TestStripANSIAndCarriageReturns(t *testing.T) {
	if got := stripANSI("\x1b[?25lpulling manifest \x1b[K"); got != "pulling manifest " {
		t.Fatalf("got %q", got)
	}
	advance, token, _ := scanLinesOrReturns([]byte("10%\r20%\n"), false)
	if advance != 4 || string(token) != "10%" {
		t.Fatalf("advance %d token %q", advance, token)
	}
}

func TestUnpackWritesAnExecutableOnlyWhenChanged(t *testing.T) {
	path := filepath.Join(t.TempDir(), "bin", "bilc")
	if err := unpack(path, []byte("v1")); err != nil {
		t.Fatal(err)
	}
	info, err := os.Stat(path)
	if err != nil || (runtime.GOOS != "windows" && info.Mode().Perm()&0o100 == 0) {
		t.Fatalf("stat %v, mode %v", err, info.Mode())
	}
	before := info.ModTime()
	if err := unpack(path, []byte("v1")); err != nil {
		t.Fatal(err)
	}
	if again, _ := os.Stat(path); !again.ModTime().Equal(before) {
		t.Fatal("rewrote an unchanged bilc")
	}
	if err := unpack(path, []byte("v2")); err != nil {
		t.Fatal(err)
	}
	if got, _ := os.ReadFile(path); string(got) != "v2" {
		t.Fatalf("got %q", got)
	}
	if entries, _ := os.ReadDir(filepath.Dir(path)); len(entries) != 1 {
		t.Fatalf("left temporary files: %v", entries)
	}
}

// TestWorkflows walks the window through a first run, step by step, then playing.
// BILC_APP_SNAPSHOT=dir saves a picture of each stage there.
func TestWorkflows(t *testing.T) {
	a := test.NewApp()
	defer a.Quit()
	a.Settings().SetTheme(appTheme{})
	w := a.NewWindow("BILC")
	u := &ui{app: a, window: w}
	u.run = &runner{log: u.appendLog, bilc: "/usr/bin/bilc"}
	w.SetContent(u.build(fyne.NewStaticResource("logo.svg", logoSVG)))
	w.Resize(fyne.NewSize(540, 780))
	snap := func(name string) {
		dir := os.Getenv("BILC_APP_SNAPSHOT")
		if dir == "" {
			return
		}
		file, err := os.Create(filepath.Join(dir, name+".png"))
		if err != nil {
			t.Fatal(err)
		}
		defer file.Close()
		if err := png.Encode(file, w.Canvas().Capture()); err != nil {
			t.Fatal(err)
		}
	}
	snap("0-checking")
	if u.playButton.Disabled() == false {
		t.Fatal("Start before checking")
	}

	fresh := state{bilc: true}
	u.apply(fresh)
	if !u.tools.body.Visible() || u.models.body.Visible() || !u.installOllama.Visible() {
		t.Fatal("a fresh computer starts at step 1")
	}
	snap("1-fresh")

	withOllama := state{bilc: true, ollama: true, ollamaUp: true}
	u.apply(withOllama)
	if u.tools.body.Visible() || !u.models.body.Visible() || u.addChoice.Selected != suggestions[0].label {
		t.Fatal("step 2 opens with the recommended model chosen")
	}
	snap("2-models")
	u.addChoice.SetSelected(otherModel)
	if !u.addOther.Visible() {
		t.Fatal("another model needs a name box")
	}
	u.addChoice.SetSelected(suggestions[0].label)

	missing := withOllama
	missing.offered = []string{"llama3.2:3b"}
	u.apply(missing)
	if !u.models.body.Visible() || len(u.rowActions) != 2 {
		t.Fatal("an offered model that isn't downloaded keeps step 2 open, with Download and Remove")
	}
	snap("2b-not-downloaded")

	u.setBusy(true)
	u.models.progress.SetValue(0.45)
	u.models.progress.Show()
	u.cancelButton.Show()
	u.models.say("Downloading llama3.2:3b… 45% · 908 MB of 2.0 GB", info)
	snap("2c-downloading")
	u.models.progress.Hide()
	u.cancelButton.Hide()
	u.setBusy(false)

	offered := missing
	offered.installed = []ollamaModel{{"llama3.2:3b", "2.0 GB"}}
	u.apply(offered)
	if !u.pairing.body.Visible() || !u.pairForm.Visible() || u.pairedBox.Visible() {
		t.Fatal("step 3 opens to connect")
	}
	u.codeEntry.SetText("abc")
	u.pair()
	if !u.pairing.message.Visible() {
		t.Fatal("a short code is explained")
	}
	snap("3-connect")

	ready := offered
	ready.paired = true
	ready.installed = append(ready.installed, ollamaModel{"llama3.2:1b", "1.3 GB"})
	u.apply(ready)
	if u.playButton.Disabled() || u.pairing.body.Visible() {
		t.Fatal("ready to play")
	}
	snap("4-ready")
	u.models.change.OnTapped()
	if !u.models.body.Visible() {
		t.Fatal("Change reopens a finished step")
	}
	snap("4b-change-models")
	u.models.change.OnTapped()

	u.serving = true
	u.renderPlay(true)
	u.onRunLine("Connected to server.")
	if u.playStatus.Text != "Online" || u.playButton.Text != "Stop" {
		t.Fatalf("status %q, button %q", u.playStatus.Text, u.playButton.Text)
	}
	snap("5-online")
	u.onRunLine("Match started: llama3.2:3b argues pro.")
	snap("6-debate")
	u.onRunLine("Stopped offering llama3.2:3b: it was removed on the website. Add it again to offer it.")
	u.refreshing.Wait()
	if !strings.Contains(u.models.message.Text, "llama3.2:3b was removed on the website") {
		t.Fatalf("models message %q", u.models.message.Text)
	}
	u.onRunLine("BILC 0.5.0 is available (you have 0.4.0). To update: curl ...")
	if !u.update.Visible() {
		t.Fatal("updates are offered")
	}
	u.onRunLine("bilc: the server no longer accepts this device")
	if !strings.Contains(u.runErr, "Connect it again") {
		t.Fatalf("runErr %q", u.runErr)
	}
}

// Start runs `bilc run` and follows what it prints; here a stand-in connects, then fails.
func TestStartFollowsBilcRun(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("uses a shell script as bilc")
	}
	fake := filepath.Join(t.TempDir(), "bilc")
	script := "#!/bin/sh\nif [ \"$1\" = run ]; then echo 'Connected to server.' >&2; sleep 0.2; echo 'bilc: reach server: connection refused' >&2; exit 1; fi\n"
	if err := os.WriteFile(fake, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	a := test.NewApp()
	defer a.Quit()
	w := a.NewWindow("BILC")
	u := &ui{app: a, window: w}
	u.run = &runner{log: u.appendLog, bilc: fake}
	w.SetContent(u.build(fyne.NewStaticResource("logo.svg", logoSVG)))
	u.apply(state{bilc: true, ollama: true, offered: []string{"m"}, paired: true})
	stopped := make(chan struct{})
	var status, detail, button string
	u.stopped = func() {
		status, detail, button = u.playStatus.Text, u.playDetail.Text, u.playButton.Text
		close(stopped)
	}
	u.togglePlay()
	select {
	case <-stopped:
	case <-time.After(5 * time.Second):
		t.Fatal("never showed that bilc run stopped")
	}
	u.refreshing.Wait()
	if status != "Stopped" || !strings.Contains(detail, "Couldn't reach") || button != "Start" {
		t.Fatalf("status %q, detail %q, button %q", status, detail, button)
	}
}

// When the last model goes (here or on the website), playing stops and says why.
func TestRemovingTheLastModelStopsPlaying(t *testing.T) {
	a := test.NewApp()
	defer a.Quit()
	w := a.NewWindow("BILC")
	u := &ui{app: a, window: w}
	u.run = &runner{log: u.appendLog}
	// On the UI "thread": a log redraw an earlier test scheduled may still fire.
	onUI(func() {
		w.SetContent(u.build(fyne.NewStaticResource("logo.svg", logoSVG)))
		u.apply(state{bilc: true, ollama: true, offered: []string{"m"}, paired: true})
		u.serving, u.restartPlay = true, true
		u.apply(state{bilc: true, ollama: true, paired: true})
	})
	if u.restartPlay || !strings.Contains(u.runErr, "No models left") {
		t.Fatalf("restartPlay %v, runErr %q", u.restartPlay, u.runErr)
	}
}

func TestInstancesGetTheirOwnSettingsAndDevice(t *testing.T) {
	t.Setenv("BILC_CONFIG_DIR", "")
	id, title := instance("B")
	if id != "com.chickenfaight.bilc.B" || !strings.HasSuffix(title, "(B)") {
		t.Fatalf("id %q, title %q", id, title)
	}
	if dir := os.Getenv("BILC_CONFIG_DIR"); !strings.HasSuffix(dir, filepath.Join("bilc-instances", "B")) {
		t.Fatalf("config dir %q", dir)
	}
	t.Setenv("BILC_CONFIG_DIR", "")
	if id, _ := instance("../x"); id != "com.chickenfaight.bilc" || os.Getenv("BILC_CONFIG_DIR") != "" {
		t.Fatalf("a strange name is ignored, got %q", id)
	}
}
