# Read aloud (Hisho add-on)

## What it does

Every Claude Code reply on your workstation is read aloud with Kokoro, a local voice model that
runs on the CPU. A reply that arrives while another is being read waits its turn; Repeat replays
the last one; "From: <thread>." is said when the voice moves to another thread. A reader window
opens next to the Claude app while reading: the thread in a band of its own colour (a click opens
it), what was asked, the sentence being spoken highlighted, and an opacity slider. Keys are
Hyprland (Omarchy) binds, refused if already in use; without Hyprland replies are still read
aloud, with no keys or reader window.

When the default audio output is broken (PipeWire shows it in error, as Dante is without its
clock) the voice reads on another output instead and says so once: the `fallback_output` setting
if that one works, else a USB or Bluetooth headset before HDMI. A player that takes no audio for
4 seconds is dropped and the sentence is said again on another output; with no working output
at all you get "No working audio output" and reading stops, the run kept for Repeat. It never
hangs silently. The dashboard's **Status** shows the output in use and any output in error.

The voice fits each computer and leaves it free while it reads. On install and update it is
timed silently (`read_aloud.py calibrate`, also redone when the processor or onnxruntime changes)
and uses the fewest processor cores that make speech at least 5 times faster than it plays and a
first sentence in 0.6 s or less (else the quickest to start),
never more than half the real cores; a run with many gaps moves it up one step. It runs at low
priority (nice 10, idle disk), with no busy-waiting. A computer too slow even then is told so
plainly at install and in **Status**. A graphics card is used when onnxruntime offers one
(CUDA, ROCm, DirectML or Core ML): install `onnxruntime-gpu` in
`~/.local/share/hisho/read-aloud/venv` yourself (a large download, so it isn't done for you);
`use_gpu: no` keeps it on the processor. Gaps where the next sentence wasn't ready are logged
in `~/.local/state/hisho/read-aloud/read-aloud.log` ("voice behind").

## What it needs

- You need:
  - Nothing beyond Hisho on the workstation: Claude Code, PipeWire and about 600 MB of disk for the local voice
  - Optional: Hyprland (Omarchy) for the keys and the reader window
- Runs on: the workstation (Fleet.yaml `workstation`)
- Commands on that machine: `python3`, `pw-cat`, `curl`, `sha256sum`
- Settings in `~/Hisho/System/Config/Addons/read-aloud.yaml`:
  - `voice` (str, default `af_heart`)
  - `speed` (int, default `100`)
  - `opacity` (int, default `90`)
  - `auto_open` (bool, default `True`)
  - `screen_hides_reader` (bool, default `True`)
  - `announce_thread` (bool, default `True`)
  - `auto_pause` (bool, default `True`)
  - `title_size` (int, default `2`)
  - `output` (str, optional)
  - `fallback_output` (str, optional)
  - `quiet_while_playing` (str, optional)
  - `cpu_threads` (str, default `auto`)
  - `use_gpu` (str, default `auto`)
  - `low_priority` (bool, default `True`)
  - `key_read` (str, default `SUPER + ALT + T`)
  - `key_repeat` (str, default `SUPER + ALT + R`)
  - `key_stop` (str, default `SUPER + ALT + X`)
  - `key_mute` (str, default `SUPER + ALT + M`)
  - `key_reader` (str, default `SUPER + ALT + V`)
  - `key_open` (str, default `SUPER + ALT + O`)
  - `key_pause` (str, default `SUPER + ALT + P`)
  - `key_rename` (str, default `SUPER + ALT + N`)
  - `key_skip` (str, default `SUPER + ALT + J`)
  - `key_clear` (str, default `SUPER + ALT + C`)
  - `kokoro_onnx` (str, default `0.4.7`)

## How to install

On the dashboard: **Add-ons > Store > Read aloud > Install**. Or from a terminal:

```bash
hisho addon install read-aloud --on souko
```

Hisho takes the newest version from this repository and copies it to the machine it runs on, runs its install and turns it on. Updates show as **Update
available** on its Store card; **Roll back** returns to the version before.

The Souko installer installs it by itself (`HISHO_READ_ALOUD=no` skips it). The venv and the voice
model (sha256-checked) are downloaded on install into `~/.local/share/hisho/read-aloud`.

## How to use

Once installed, every Claude Code reply is read aloud. Keys (Hyprland): Super+Alt+T reads the highlighted text, R repeats, X stops, M turns read aloud on or off (where replies play on Home Assistant, the same switch as Home Assistant's read aloud switch), V shows or hides the reader window, O opens the thread, P pauses (also with nothing playing: replies wait and resume reads them all; mute drops them), J skips to the next reply, C clears the queue (every reply waiting and the one being read are dropped and a pause ends, for after a long pause when you have read them yourself; also the **Clear the queue** button). Its page (**Add-ons > Read aloud**) sets the voice, speed, opacity and keys.

### Replies from Claude on another machine

Claude threads that run on another machine (Kihon) are read on the workstation too. On that machine, add this
Stop hook to `~/.claude/settings.json` (the folder is wherever this repository is checked out there):

```json
{"type": "command", "command": "python3 ~/code/addons/hisho-addon-read-aloud/read_aloud.py forward main|souko", "timeout": 10}
```

and, so a thread's message is read the moment it is posted rather than when its turn ends, this PostToolUse hook
(matcher `mcp__hearthbot__post_message|mcp__hearthbot__post_widget|mcp__claude-code-remote__send_message`):

```json
{"type": "command", "command": "python3 ~/code/addons/hisho-addon-read-aloud/read_aloud.py forward-post main|souko", "timeout": 10}
```

It sends each reply over ssh (that machine must reach the workstation with a key) and returns at once; `main|souko`
gives it to the first workstation that answers, and when none is on the reply is dropped after a few seconds. A
claude.ai project thread is read from what it posts to you (its post_message text); a refused post is not read.
The installer adds the local versions of both hooks (`hook` and `post`) on the workstation itself.

With `output: ha` (or `HOST:ha`, through that machine's Hisho) the reader stays on the workstation (window, queue,
keys) and each sentence plays on Home Assistant's read aloud speaker, set in the Hisho integration's options.

`forward ha` instead reads the replies on Home Assistant's read aloud speaker from that machine itself (Kihon): its
own reader (no window, no voice venv needed) sends them a sentence at a time, so pause, skip, clear, stop and repeat work on
them. A workstation whose output is `HOST:ha` hands its keys (pause, skip, clear, stop, repeat, mute, open, name) to HOST's
reader whenever it has nothing playing itself, over ssh to HOST's `~/.local/bin/say-it` (link it to `bin/say-it`
there). Its dashboard buttons do the same while it is on.

## Settings

On its page or in `~/Hisho/System/Config/Addons/read-aloud.yaml`: the Kokoro voice, speed, the
reader's opacity, whether the reader opens by itself, whether the thread is announced, the output to always read on
(`output`, such as `dante_tx`, so a game stream that makes itself the default doesn't take the voice), the output to read on
when the default one is broken (`fallback_output`, a PipeWire node name such as
`alsa_output.usb-SteelSeries_Arctis_Nova_Pro_Wireless-00.analog-stereo` from `wpctl status` /
`pw-dump`; empty picks one), the voice's cores (`cpu_threads`: `auto` measures, a number overrides),
`use_gpu` and `low_priority`, and the keys (`none` leaves a key out). Defaults: Super+Alt+T read the highlighted text, R repeat, X stop, M
mute, V reader window, O open the thread, P pause / resume.

## How to remove

**Add-ons > Store > Read aloud > Remove**, or `hisho addon remove read-aloud`. Removes the Claude Code hook and the keys; the venv and voice model stay in
`~/.local/share/hisho/read-aloud`. Your settings stay in
`~/Hisho/System/Config/Addons/read-aloud.yaml`.

## License

Source-available under the [PolyForm Shield License 1.0.0](LICENSE.md): free to use, change and share,
for any purpose except offering a product that competes with Hisho (reselling it, for example).
