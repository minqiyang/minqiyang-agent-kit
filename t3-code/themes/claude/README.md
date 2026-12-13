# Claude theme for T3 Code

## What it does

`claude.json` is a T3 Code theme in the look of Claude Desktop. It is not an official Anthropic theme.

- The light variant has a warm paper canvas (`#f9f7f4`) with near-white cards for user messages, the composer, and
  the selected sidebar row. Buttons, switches, and focus rings use Claude blue (`#257de0`).
- The dark variant uses a near-black canvas (`#191919`) with a lighter blue (`#519ced`).
- Primary text in the sidebar, settings, chat, and composer is at full strength instead of faded, closer to Claude
  Desktop.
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
- Custom themes do not show the Nightly artwork in the sidebar header. Only T3 Code's built-in themes do.
- The `css` field also styles note cards from a separate side-agent tool (links ending in `#t3-heads-up`). Without
  that tool those rules match nothing.
