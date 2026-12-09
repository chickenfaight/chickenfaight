package main

import (
	"image/color"

	"fyne.io/fyne/v2"
	"fyne.io/fyne/v2/theme"
)

// The web app's charcoal and red (frontend/app/globals.css), converted from OKLCH.
var (
	canvasColor  = rgb(0x16, 0x17, 0x1a)
	surfaceColor = rgb(0x1f, 0x20, 0x23)
	raisedColor  = rgb(0x29, 0x2a, 0x2e)
	insetColor   = rgb(0x12, 0x13, 0x15)
	inkColor     = rgb(0xf5, 0xf3, 0xef)
	mutedColor   = rgb(0xaf, 0xb1, 0xb8)
	faintColor   = rgb(0x8d, 0x8f, 0x97)
	accentColor  = rgb(0xd4, 0x2e, 0x3d)
	accentInk    = rgb(0xfd, 0x8a, 0x8f)
	winColor     = rgb(0x58, 0xda, 0x98)
	goldColor    = rgb(0xe8, 0xb9, 0x4a)
	lineColor    = color.NRGBA{R: 0xff, G: 0xff, B: 0xff, A: 0x2b}
)

func rgb(r, g, b uint8) color.NRGBA { return color.NRGBA{R: r, G: g, B: b, A: 0xff} }

// appTheme is always dark, like the website.
type appTheme struct{}

func (appTheme) Color(name fyne.ThemeColorName, _ fyne.ThemeVariant) color.Color {
	switch name {
	case theme.ColorNameBackground:
		return canvasColor
	case theme.ColorNameOverlayBackground, theme.ColorNameMenuBackground, theme.ColorNameHeaderBackground:
		return surfaceColor
	case theme.ColorNameInputBackground:
		return insetColor
	case theme.ColorNameButton:
		return raisedColor
	case theme.ColorNameHover:
		return color.NRGBA{R: 0xff, G: 0xff, B: 0xff, A: 0x10}
	case theme.ColorNamePrimary, theme.ColorNameFocus, theme.ColorNameSelection:
		return accentColor
	case theme.ColorNameForegroundOnPrimary:
		return color.White
	case theme.ColorNameForeground:
		return inkColor
	case theme.ColorNamePlaceHolder, theme.ColorNameDisabled:
		return faintColor
	case theme.ColorNameInputBorder, theme.ColorNameSeparator:
		return lineColor
	case theme.ColorNameSuccess:
		return winColor
	case theme.ColorNameError:
		return accentInk
	}
	return theme.DefaultTheme().Color(name, theme.VariantDark)
}

func (appTheme) Font(style fyne.TextStyle) fyne.Resource { return theme.DefaultTheme().Font(style) }
func (appTheme) Icon(name fyne.ThemeIconName) fyne.Resource {
	return theme.DefaultTheme().Icon(name)
}

func (appTheme) Size(name fyne.ThemeSizeName) float32 {
	switch name {
	case theme.SizeNameInputRadius, theme.SizeNameSelectionRadius:
		return 8
	case theme.SizeNameText:
		return 14
	}
	return theme.DefaultTheme().Size(name)
}
