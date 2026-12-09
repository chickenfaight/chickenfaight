// Package match is BILC's MatchHandler: it plays one match at a time,
// forwarding each TURN_REQUEST's messages to the local model unchanged and
// streaming the output back as MATCH_RESPONSE. Game rules stay on the server.
package match

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"sync"
	"time"

	"github.com/chickenfaight/chickenfaight/bilc/internal/model"
	"github.com/chickenfaight/chickenfaight/bilc/internal/protocol"
)

// Send queues a frame on the current connection; false means it is gone.
type Send = func(typ string, payload any) bool

// Warmer is a model that can be loaded ahead of its first turn.
type Warmer interface {
	Warm(ctx context.Context) error
}

// Handler handles MATCH_ASSIGN, TURN_REQUEST, MATCH_END, and FORFEIT. It
// never retries a failed turn: the server decides what a failure means.
type Handler struct {
	Model model.Model
	// More offered models by name, for a MATCH_ASSIGN that names one; the
	// default Model plays when it names none (or names the default).
	Models map[string]model.Model
	// The default model's name, so a MATCH_ASSIGN naming it finds it.
	DefaultName string
	Log         io.Writer // nil discards progress messages
	// OnRemove deletes a model from the config after MODEL_REMOVE; nil skips that.
	OnRemove func(name string) error

	mu      sync.Mutex
	matchID string          // the assigned match, or ""
	playing model.Model     // this match's model; nil if it named one not offered
	removed map[string]bool // removed on the website (MODEL_REMOVE) since this run started
	turn    *turn           // the turn in progress, or nil
	workers sync.WaitGroup
}

type turn struct {
	id     string
	cancel context.CancelFunc
	model  model.Model
}

// Handle processes one frame and reports whether it was a match message.
// ctx is the connection's: when the connection ends, so do its turns.
func (h *Handler) Handle(ctx context.Context, env protocol.Envelope, send Send) bool {
	switch env.Type {
	case protocol.TypeMatchAssign:
		var assign protocol.MatchAssign
		if json.Unmarshal(env.Payload, &assign) != nil || assign.MatchID == "" {
			send(protocol.TypeError, protocol.Error{Code: protocol.CodeBadMessage, Message: "Invalid MATCH_ASSIGN"})
			return true
		}
		h.assign(ctx, assign, send)
	case protocol.TypeTurnRequest:
		var request protocol.TurnRequest
		if json.Unmarshal(env.Payload, &request) != nil || request.TurnID == "" || request.MatchID == "" {
			send(protocol.TypeError, protocol.Error{Code: protocol.CodeBadMessage, Message: "Invalid TURN_REQUEST"})
			return true
		}
		h.startTurn(ctx, request, send)
	case protocol.TypeMatchEnd:
		var end protocol.MatchEnd
		_ = json.Unmarshal(env.Payload, &end)
		if h.finish(end.MatchID) {
			h.logf("Match finished: %s.\n", end.Status)
		}
	case protocol.TypeForfeit:
		var forfeit protocol.Forfeit
		_ = json.Unmarshal(env.Payload, &forfeit)
		// MATCH_END follows and frees the device; until then, stop any turn.
		h.mu.Lock()
		if forfeit.MatchID == h.matchID {
			h.stopTurn()
		}
		h.mu.Unlock()
		h.logf("Your model forfeited the match (%s).\n", forfeit.Reason)
	case protocol.TypeModelRemove:
		var remove protocol.ModelRemove
		if json.Unmarshal(env.Payload, &remove) != nil || remove.Name == "" {
			send(protocol.TypeError, protocol.Error{Code: protocol.CodeBadMessage, Message: "Invalid MODEL_REMOVE"})
			return true
		}
		h.remove(remove.Name)
	default:
		return false
	}
	return true
}

// Disconnected stops the turn in progress; the server re-sends MATCH_ASSIGN
// if the device reconnects while the match is still on.
func (h *Handler) Disconnected() {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.stopTurn()
}

// Wait returns once every turn worker has exited.
func (h *Handler) Wait() {
	h.workers.Wait()
}

func (h *Handler) assign(ctx context.Context, assign protocol.MatchAssign, send Send) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.matchID != "" && h.matchID != assign.MatchID {
		send(protocol.TypeError, protocol.Error{Code: protocol.CodeBusy, Message: "Already playing another match"})
		return
	}
	if h.matchID == assign.MatchID {
		return // re-sent after a reconnect
	}
	h.matchID = assign.MatchID
	h.playing = h.choose(assign.Model)
	if h.playing == nil {
		// Only offered models play: the server can't pick anything else on this machine.
		h.logf("Match started, but it asked for %q, which this device doesn't offer.\n", assign.Model)
		return
	}
	if assign.Model != "" {
		h.logf("Match started: %s argues %s.\n", assign.Model, assign.Side)
	} else {
		h.logf("Match started: your model argues %s.\n", assign.Side)
	}
	if warmer, ok := h.playing.(Warmer); ok {
		// Load the model while the players write their prompts.
		h.workers.Go(func() {
			warmCtx, cancel := context.WithTimeout(ctx, 2*time.Minute)
			defer cancel()
			_ = warmer.Warm(warmCtx)
		})
	}
}

func (h *Handler) startTurn(ctx context.Context, request protocol.TurnRequest, send Send) {
	fail := func(code, message string) {
		send(protocol.TypeError, protocol.Error{Code: code, Message: message, TurnID: request.TurnID})
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.matchID == "" {
		// Restarted mid-match before the server re-sent MATCH_ASSIGN.
		h.matchID = request.MatchID
		h.playing = h.Model
	}
	if h.playing == nil {
		fail(protocol.CodeModelUnavailable, "That model isn't offered by this device")
		return
	}
	if request.MatchID != h.matchID {
		fail(protocol.CodeBusy, "Already playing another match")
		return
	}
	if h.turn != nil {
		fail(protocol.CodeBusy, "A turn is already in progress")
		return
	}
	deadline, err := time.Parse(time.RFC3339Nano, request.Deadline)
	if err != nil {
		fail(protocol.CodeBadMessage, "Invalid deadline")
		return
	}
	turnCtx, cancel := context.WithDeadline(ctx, deadline)
	current := &turn{id: request.TurnID, cancel: cancel, model: h.playing}
	h.turn = current
	messages := make([]model.Message, len(request.Messages))
	for i, m := range request.Messages {
		messages[i] = model.Message{Role: m.Role, Content: m.Content}
	}
	h.workers.Go(func() {
		defer h.endTurn(current)
		h.play(turnCtx, ctx, current.model, request.TurnID, model.TurnRequest{Messages: messages, MaxTokens: request.MaxTokens}, send)
	})
}

// play streams one turn. Once the turn is cancelled (match over, connection
// lost), nothing more is sent for it; a passed deadline is MODEL_TIMEOUT.
func (h *Handler) play(turnCtx, connCtx context.Context, local model.Model, turnID string, request model.TurnRequest, send Send) {
	fail := func(err error) {
		if turnCtx.Err() != nil && !errors.Is(turnCtx.Err(), context.DeadlineExceeded) || connCtx.Err() != nil {
			return // cancelled on purpose
		}
		code := protocol.CodeModelError
		switch {
		case errors.Is(turnCtx.Err(), context.DeadlineExceeded), errors.Is(err, context.DeadlineExceeded):
			code = protocol.CodeModelTimeout
		case errors.Is(err, model.ErrUnavailable):
			code = protocol.CodeModelUnavailable
		}
		h.logf("Turn failed: %s.\n", code)
		send(protocol.TypeError, protocol.Error{Code: code, Message: "Local model turn failed", TurnID: turnID})
	}
	chunks, err := local.Stream(turnCtx, request)
	if err != nil {
		fail(err)
		return
	}
	sent := 0
	for chunk := range chunks {
		if turnCtx.Err() != nil {
			continue // drain without forwarding late output
		}
		switch {
		case chunk.Err != nil:
			fail(chunk.Err)
			return
		case chunk.Delta != "":
			sent += len(chunk.Delta)
			if !send(protocol.TypeMatchResponse, protocol.MatchResponse{TurnID: turnID, Delta: chunk.Delta}) {
				return
			}
		}
		if chunk.Done {
			send(protocol.TypeMatchResponse, protocol.MatchResponse{TurnID: turnID, Done: true, FinishReason: chunk.FinishReason})
			h.logf("Turn done: sent %d characters.\n", sent)
			return
		}
	}
	// Closed without a result: cancelled, timed out, or an incomplete stream.
	fail(fmt.Errorf("%w: stream ended early", model.ErrBadResponse))
}

func (h *Handler) finish(matchID string) bool {
	h.mu.Lock()
	defer h.mu.Unlock()
	if matchID == "" || matchID != h.matchID {
		return false
	}
	h.stopTurn()
	h.matchID = ""
	h.playing = nil
	return true
}

// choose is the offered model named name ("" for the default), or nil.
// remove stops playing a model its owner removed on the website, and deletes it from the config.
func (h *Handler) remove(name string) {
	h.mu.Lock()
	if h.removed == nil {
		h.removed = map[string]bool{}
	}
	h.removed[name] = true
	h.mu.Unlock()
	if h.OnRemove != nil {
		if err := h.OnRemove(name); err != nil {
			h.logf("Couldn't stop offering %s: %v\n", name, err)
			return
		}
	}
	h.logf("Stopped offering %s: it was removed on the website. Add it again to offer it.\n", name)
}

func (h *Handler) choose(name string) model.Model {
	if h.removed[name] || (name == "" && h.removed[h.DefaultName]) {
		return nil
	}
	if name == "" || name == h.DefaultName {
		return h.Model
	}
	return h.Models[name]
}

// stopTurn cancels the turn in progress; h.mu must be held.
func (h *Handler) stopTurn() {
	if h.turn != nil {
		h.turn.cancel()
		h.turn = nil
	}
}

func (h *Handler) endTurn(t *turn) {
	t.cancel()
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.turn == t {
		h.turn = nil
	}
}

func (h *Handler) logf(format string, args ...any) {
	if h.Log != nil {
		fmt.Fprintf(h.Log, format, args...)
	}
}
