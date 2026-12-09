package main

import (
	"fmt"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"unicode"
)

// What's on this computer, read from `ollama list`, `bilc model list`, and `bilc status`.
type state struct {
	ollama    bool          // installed
	ollamaUp  bool          // answering, so installed is known
	installed []ollamaModel // downloaded models
	bilc      bool
	offered   []string
	paired    bool
	pairNote  string // a caveat about the pairing, shown under step 3
}

type ollamaModel struct{ name, size string }

func (s state) toolsDone() bool { return s.ollama && s.bilc }

// modelsDone needs one offered model, and every offered model downloaded (when Ollama can say).
func (s state) modelsDone() bool {
	if len(s.offered) == 0 {
		return false
	}
	for _, name := range s.offered {
		if !s.downloaded(name) {
			return false
		}
	}
	return true
}

// downloaded reports whether Ollama has the model; true when Ollama isn't answering, since then
// nobody knows, and bilc run will start Ollama and check for itself.
func (s state) downloaded(name string) bool {
	if !s.ollamaUp {
		return true
	}
	return s.size(name) != "" || slices.ContainsFunc(s.installed, func(m ollamaModel) bool { return sameModel(m.name, name) })
}

func (s state) size(name string) string {
	for _, m := range s.installed {
		if sameModel(m.name, name) {
			return m.size
		}
	}
	return ""
}

// sameModel treats "llama3.2" and "llama3.2:latest" as one model, as Ollama does.
func sameModel(a, b string) bool {
	tag := func(name string) string {
		if !strings.Contains(name, ":") {
			return name + ":latest"
		}
		return name
	}
	return strings.EqualFold(tag(a), tag(b))
}

// parseOllama reads `ollama list`: a header, then NAME, ID, SIZE (two fields, e.g. "2.0 GB"), MODIFIED.
func parseOllama(out string) []ollamaModel {
	var models []ollamaModel
	for i, line := range strings.Split(strings.TrimSpace(out), "\n") {
		fields := strings.Fields(line)
		if i == 0 || len(fields) == 0 {
			continue
		}
		model := ollamaModel{name: fields[0]}
		if len(fields) >= 4 {
			model.size = fields[2] + " " + fields[3]
		}
		models = append(models, model)
	}
	return models
}

func parseOllamaList(out string) []string {
	var names []string
	for _, m := range parseOllama(out) {
		names = append(names, m.name)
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

// parseStatus reads the "Paired:" line of `bilc status`: whether this computer is paired, and a
// caveat to show with it.
func parseStatus(out string) (paired bool, note string) {
	for _, line := range strings.Split(out, "\n") {
		rest, ok := strings.CutPrefix(line, "Paired:")
		if !ok {
			continue
		}
		rest = strings.TrimSpace(rest)
		switch {
		case strings.HasPrefix(rest, "yes (server accepts"):
			return true, ""
		case strings.HasPrefix(rest, "yes"):
			return true, "Couldn't reach the server to double-check, so this may be out of date."
		case strings.HasPrefix(rest, "no;"):
			return false, "The website no longer accepts this computer (it may have been removed there). Connect it again."
		}
		return false, ""
	}
	return false, ""
}

// normalizeCode turns what a player pasted ("abcd efgh", "ABCD-EFGH") into ABCD-EFGH, or "" if it
// isn't eight letters and digits.
func normalizeCode(text string) string {
	var code []rune
	for _, r := range strings.ToUpper(text) {
		switch {
		case r == '-' || unicode.IsSpace(r):
		case r < unicode.MaxASCII && (unicode.IsLetter(r) || unicode.IsDigit(r)):
			code = append(code, r)
		default:
			return ""
		}
	}
	if len(code) != 8 {
		return ""
	}
	return string(code[:4]) + "-" + string(code[4:])
}

var pullProgress = regexp.MustCompile(`(\d{1,3})%.*?([\d.]+ ?[KMGT]?B)/([\d.]+ ?[KMGT]?B)`)

// parsePull reads one `ollama pull` progress line ("pulling 74701a8c35f6:  45% ▕██  ▏ 908 MB/2.0 GB ...")
// into a fraction and words; ok is false for other lines.
func parsePull(line string) (fraction float64, words string, ok bool) {
	match := pullProgress.FindStringSubmatch(line)
	if match == nil {
		return 0, "", false
	}
	percent, _ := strconv.Atoi(match[1])
	return float64(percent) / 100, fmt.Sprintf("%d%% · %s of %s", percent, match[2], match[3]), true
}

// friendly turns a failed command's output into one sentence for players: the last "bilc: ..." or
// "Error: ..." line, with the usual causes said plainly.
func friendly(output string, fallback string) string {
	message := ""
	for _, line := range strings.Split(output, "\n") {
		line = strings.TrimSpace(line)
		if rest, ok := strings.CutPrefix(line, "bilc: "); ok {
			message = rest
		} else if rest, ok := strings.CutPrefix(line, "Error: "); ok {
			message = rest
		}
	}
	lower := strings.ToLower(message)
	switch {
	case message == "":
		return fallback
	case strings.Contains(lower, "pairing code is wrong"):
		return "That code didn't work. It may be mistyped, used already, or older than 10 minutes. Get a new code and try again."
	case strings.Contains(lower, "reach server"), strings.Contains(lower, "connection refused"), strings.Contains(lower, "no such host"):
		return "Couldn't reach the Chicken fAIght server. Check your internet connection and try again."
	case strings.Contains(lower, "no longer accepts this device"), strings.Contains(lower, "isn't paired"):
		return "This computer isn't connected to your account anymore. Connect it again in step 3."
	case strings.Contains(lower, "file does not exist"), strings.Contains(lower, "manifest unknown"):
		return "Ollama has no model by that name. Check the spelling on ollama.com/library."
	case strings.Contains(lower, "max retries"), strings.Contains(lower, "timeout"), strings.Contains(lower, "network"):
		return "The download stopped. Check your internet connection and try again."
	case strings.HasPrefix(lower, "check model"):
		return "Ollama couldn't load one of your models. Download it again in step 2, or remove it."
	case strings.Contains(lower, "at most") && strings.Contains(lower, "models"):
		return "You can offer at most 16 models. Remove one first."
	}
	message = strings.TrimSuffix(strings.TrimPrefix(message, "pairing failed: "), ".")
	return strings.ToUpper(message[:1]) + message[1:] + "."
}
