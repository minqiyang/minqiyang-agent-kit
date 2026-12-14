# Claude theme for T3 Code

## What it does

`claude.json` is a T3 Code theme in the look of Claude Duet and Claude Desktop. It is not an official Anthropic theme.

- The light variant follows Claude Duet: a white canvas (`#ffffff`), a light gray sidebar (`#fafafa`), and neutral
  gray text and borders. The selected sidebar row is flat gray with a short dark bar at its left edge. Buttons,
  switches, and focus rings use Claude blue (`#257de0`).
- In the light variant, the user message bubble takes its color from the model that the thread uses: peach (`#f6d0bd`)
  for Claude, light blue (`#e0ebf9`) for Gemini, light green (`#d9f4e4`) for GPT, and gray (`#f3f3f3`) for any other
  model.
- The dark variant uses a near-black canvas (`#191919`) with a lighter blue (`#519ced`).
- Primary text in the sidebar, settings, chat, and composer is at full strength instead of faded, closer to Claude
  Desktop.
- The composer card has 14px corners, as in Claude Duet, and the prompt has a 24px line height. In the light variant,
  the card also follows Claude Duet: one 1px ring of 12% black, a soft shadow that darkens while the composer has
  focus, and a black 28px send button with 8px corners.
- The composer is compact, as in Claude Code: one row with the attach button at the left and the model picker and send
  buttons at the right. A longer prompt moves the buttons to a row under the text. The layout does not change when you
  type the first letter, so an IME candidate window (for example Squirrel) does not cover the text.
- The chat column shows one scrollbar instead of two.

## Install

```sh
t3 theme set t3-code/themes/claude/claude.json
```

To go back to the stock theme, run `t3 theme set t3-code`.

## Configure

Edit `claude.json` directly. The `colors` field holds the light palette and `variants.dark` the dark one; the `css`
field holds the custom styles. Run `t3 theme set` again after a change.

## Limits

- T3 Code themes apply to the web and desktop apps only. Mobile does not use them.
- The `css` field uses T3 Code's `data-*` selectors. A T3 Code release that renames them can break part of the layout;
  the colors keep working.
- The bubble color follows the model that is selected in the composer. The theme reads the model name from the label
  of the model picker button. All user bubbles in a thread share one color, and they change together when you select
  another model. A T3 Code release that changes the label turns every bubble gray.
- Custom themes do not show the Nightly artwork in the sidebar header. Only T3 Code's built-in themes do.
- The `css` field also styles note cards from a separate side-agent tool (links ending in `#t3-heads-up`). Without
  that tool those rules match nothing.
