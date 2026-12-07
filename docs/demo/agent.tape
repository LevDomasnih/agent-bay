# Scene: an agent starts three subagents; the third one is stopped by the capacity hook (chat scripted, hook answers real)
# Dark variant as written; `make demo` (docs/demo/render.sh) also renders the light one and recreates the
# sandbox (docs/demo/setup.sh) before each run, so the output is the same every time.

Output docs/demo/gifs/agent-dark.gif

Set Shell bash
Set FontFamily "JetBrains Mono"
Set FontSize 13
Set Width 1200
Set Height 270
Set Padding 24
Set Framerate 24
Set TypingSpeed 45ms
Set Theme "Catppuccin Mocha"

Hide
Type "source /tmp/agent-bay-demo/.bay/env.sh && clear"
Enter
Sleep 500ms
Show

Sleep 500ms
Type "agent-session-demo"
Sleep 400ms
Enter
Sleep 9s
