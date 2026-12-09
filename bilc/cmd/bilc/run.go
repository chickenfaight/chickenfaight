package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/chickenfaight/chickenfaight/bilc/internal/auth"
	"github.com/chickenfaight/chickenfaight/bilc/internal/config"
	"github.com/chickenfaight/chickenfaight/bilc/internal/conn"
	"github.com/chickenfaight/chickenfaight/bilc/internal/match"
	"github.com/chickenfaight/chickenfaight/bilc/internal/model"
	"github.com/chickenfaight/chickenfaight/bilc/internal/ollama"
	"github.com/chickenfaight/chickenfaight/bilc/internal/protocol"
	"github.com/chickenfaight/chickenfaight/bilc/internal/update"
)

const (
	installCommand = "curl -fsSL https://raw.githubusercontent.com/chickenfaight/chickenfaight/main/bilc/install.sh | sh"
	// Starting to play matters more than this check, so it gets little time.
	updateCheckTimeout = 5 * time.Second
)

type ollamaService interface {
	Wait(context.Context) error
	Close() error
}

func (c *cli) runCommand(args []string) error {
	flags := flag.NewFlagSet("run", flag.ContinueOnError)
	verbose := flags.Bool("verbose", false, "Show detailed progress")
	positional, done, err := c.parseFlags(flags, args, `Usage: bilc run [--verbose]

Ensure local Ollama is running, then connect to the server and play your
model's turns in BYOM matches until Ctrl-C.

Flags:
  --verbose  Show detailed progress
  -h, --help Show this help

Example:
  bilc run --verbose`)
	if done || err != nil {
		return err
	}
	if len(positional) != 0 {
		return errors.New("run does not accept positional arguments; use bilc run --help")
	}

	cfg, path, err := c.loadConfig()
	if err != nil {
		return err
	}
	if cfg.BilcID == "" {
		return auth.ErrNotPaired
	}
	if cfg.Model.Name == "" {
		return errors.New("no model chosen; run bilc model set --model <name>")
	}
	if modelURL, err := config.ParseHTTPURL(cfg.Model.BaseURL); err != nil {
		return fmt.Errorf("model URL in config: %w", err)
	} else if !config.IsLoopback(modelURL) {
		fmt.Fprintf(c.stderr, "warning: %s isn't on this machine; debate prompts will leave it\n", modelURL)
	}
	serverURL, err := config.ParseHTTPURL(cfg.ServerURL)
	if err != nil {
		return fmt.Errorf("server URL in config: %w", err)
	}
	c.warnIfInsecure(serverURL)
	store, err := c.credentials()
	if err != nil {
		return err
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	if err := c.checkForUpdate(ctx, cfg.ServerURL, version, *verbose); err != nil {
		return err
	}

	started := time.Now()
	ensure := c.ensureOllama
	if ensure == nil {
		ensure = func(ctx context.Context) (ollamaService, error) { return ollama.Ensure(ctx) }
	}
	service, err := ensure(ctx)
	if err != nil {
		if errors.Is(err, context.Canceled) {
			return nil
		}
		return err
	}
	defer service.Close()
	if *verbose {
		fmt.Fprintf(c.stderr, "Ollama ready after %s.\n", time.Since(started).Round(time.Millisecond))
	}
	local := &model.OpenAI{BaseURL: cfg.Model.BaseURL, Name: cfg.Model.Name}
	infoCtx, cancelInfo := context.WithTimeout(ctx, 10*time.Second)
	info, err := local.Info(infoCtx)
	cancelInfo()
	if err != nil {
		if ctx.Err() != nil {
			return nil
		}
		return fmt.Errorf("check model %s: %w", cfg.Model.Name, err)
	}
	c.reportModel(info)
	offered := []protocol.HelloModel{helloModel(info)}
	extras := map[string]model.Model{}
	// The other offered models are optional: one that's missing is skipped, not fatal.
	for _, name := range cfg.Offered()[1:] {
		extra := &model.OpenAI{BaseURL: cfg.Model.BaseURL, Name: name}
		infoCtx, cancelInfo := context.WithTimeout(ctx, 10*time.Second)
		extraInfo, err := extra.Info(infoCtx)
		cancelInfo()
		if err != nil {
			if ctx.Err() != nil {
				return nil
			}
			fmt.Fprintf(c.stderr, "warning: skipping model %s: %v\n", name, err)
			continue
		}
		c.reportModel(extraInfo)
		extras[name] = extra
		offered = append(offered, helloModel(extraInfo))
	}
	fmt.Fprintln(c.stderr, "Connecting to", cfg.ServerURL, "(Ctrl-C to stop).")

	session := &auth.Session{Client: &auth.Client{ServerURL: cfg.ServerURL}, Store: store, BilcID: cfg.BilcID}
	handler := &match.Handler{Model: local, Models: extras, DefaultName: cfg.Model.Name, Log: c.stderr,
		OnRemove: func(name string) error {
			// Reload first: the config may have changed while this ran (e.g. bilc model add).
			current, err := config.Load(path, defaultServerURL)
			if err != nil {
				return err
			}
			if !current.Remove(name) {
				return nil // already gone
			}
			return config.Save(path, current)
		}}
	defer handler.Wait()
	manager := &conn.Manager{
		URL:   socketURL(serverURL),
		Token: session.AccessToken,
		Hello: protocol.Hello{
			ProtocolVersion: protocol.Version,
			ClientVersion:   version,
			Platform:        platform(),
			Model:           offered[0],
			Models:          offered,
		},
		Log:     c.stderr,
		Handler: handler,
	}

	// Serve until Ctrl-C, a fatal connection error, or the owned Ollama exiting.
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	results := make(chan error, 2)
	go func() { results <- manager.Run(ctx) }()
	go func() { results <- service.Wait(ctx) }()
	err = <-results
	cancel()
	if other := <-results; err == nil {
		err = other
	}
	if errors.Is(err, auth.ErrNotPaired) {
		// The credentials are already gone; forget the device ID too.
		cfg.BilcID = ""
		if saveErr := config.Save(path, cfg); saveErr != nil {
			return errors.Join(err, saveErr)
		}
	}
	return err
}

// checkForUpdate prints a notice if a newer version exists, and returns
// conn.ErrOutdated if this one is too old to play. If the check itself fails,
// bilc runs anyway: the server still refuses outdated clients on connect.
func (c *cli) checkForUpdate(ctx context.Context, serverURL, current string, verbose bool) error {
	ctx, cancel := context.WithTimeout(ctx, updateCheckTimeout)
	defer cancel()
	result, err := update.Check(ctx, http.DefaultClient, serverURL, current)
	if err != nil {
		if verbose {
			fmt.Fprintf(c.stderr, "Couldn't check for updates: %v\n", err)
		}
		return nil
	}
	switch result.Status {
	case update.Unsupported:
		return conn.ErrOutdated
	case update.Available:
		fmt.Fprintf(c.stderr, "BILC %s is available (you have %s). To update: %s\n", result.Latest, current, installCommand)
	}
	return nil
}

// socketURL is the server's /v1/bilc/ws, over wss:// for https:// servers.
func socketURL(server *url.URL) string {
	u := *server
	u.Scheme = map[string]string{"http": "ws", "https": "wss"}[server.Scheme]
	u.Path = strings.TrimRight(u.Path, "/") + "/v1/bilc/ws"
	return u.String()
}

func helloModel(info model.ModelInfo) protocol.HelloModel {
	return protocol.HelloModel{Name: info.Name, ContextLength: info.ContextLength, Metadata: info.Metadata}
}

func (c *cli) reportModel(info model.ModelInfo) {
	if size, ok := info.Metadata["parameter_size"].(string); ok {
		fmt.Fprintf(c.stderr, "Model %s (%s parameters) ready.\n", info.Name, size)
	} else {
		fmt.Fprintf(c.stderr, "Model %s ready (size unknown, so it plays in the largest class).\n", info.Name)
	}
}
