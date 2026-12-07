package main

import (
	"image/png"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"testing"

	"fyne.io/fyne/v2"
	"fyne.io/fyne/v2/test"
)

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

func TestParsePaired(t *testing.T) {
	cases := map[string]string{
		"Paired:  yes (server accepts this device)\n": "Paired. (server accepts this device)",
		"Paired:  no (run bilc pair <code>)\n":        "Not paired yet.",
		"Server:  unreachable\n":                      "Not paired yet.",
	}
	for out, want := range cases {
		if got := parsePaired(out); got != want {
			t.Errorf("parsePaired(%q) = %q, want %q", out, got, want)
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

// The window builds with every step; BILC_APP_SNAPSHOT=path.png saves a picture of it.
func TestWindowBuilds(t *testing.T) {
	a := test.NewApp()
	defer a.Quit()
	a.Settings().SetTheme(appTheme{})
	w := a.NewWindow("BILC")
	u := &ui{app: a, window: w}
	u.run = &runner{log: u.appendLog}
	w.SetContent(u.build(fyne.NewStaticResource("logo.svg", logoSVG)))
	w.Resize(fyne.NewSize(560, 820))
	u.ollamaState.SetText("Ollama: installed, 2 model(s) downloaded.")
	u.bilcState.SetText("BILC: /home/you/.local/bin/bilc")
	u.offeredState.SetText("Offering: llama3.2:3b, qwen3:1.7b")
	u.pairState.SetText("Paired. (server accepts this device)")
	u.appendLog("$ ollama pull llama3.2:3b")
	u.appendLog("pulling manifest")
	if len(u.actions) == 0 || u.playButton == nil {
		t.Fatal("missing buttons")
	}
	if path := os.Getenv("BILC_APP_SNAPSHOT"); path != "" {
		file, err := os.Create(path)
		if err != nil {
			t.Fatal(err)
		}
		defer file.Close()
		if err := png.Encode(file, w.Canvas().Capture()); err != nil {
			t.Fatal(err)
		}
	}
}
