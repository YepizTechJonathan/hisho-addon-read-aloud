# Changelog

## 0.22.0

- One on/off switch. On the machine that reads on its own Home Assistant login (Kihon), Home Assistant's read aloud switch is the switch: the mute key (Super + Alt + M, on every workstation) and the Mute button flip it, and flipping it in Home Assistant mutes or unmutes Hisho too (within seconds while reading: the run stops and what waited is dropped). Before, they were two switches, and turning the Home Assistant one on read nothing while the mute was still on. Off drops replies (what Hisho held is dropped too), it never saves a backlog.

## 0.21.0

- Clear the queue: `say-it --clear`, Super + Alt + C and the **Clear the queue** button drop every reply waiting (also those Hisho holds while Home Assistant's read aloud switch is off), end the one being read and end a pause, so only new replies are read. Unlike Stop, nothing is kept for Repeat: after a long pause you have read them yourself. A workstation whose output is HOST:ha clears HOST's queue too. Logged with who asked.

## 0.20.5

- The mute key (and Mute button) on a workstation whose output is HOST:ha flips the switch of HOST's reader, where the replies are read, and the workstation follows. Before, it flipped the workstation's own switch and sent that, so with Kihon muted and Souko not, Super + Alt + M sent "mute on" and Kihon stayed muted. Every mute or unmute is logged with who asked.

## 0.20.4

- Kihon's reader calls hisho by its full path: in its own unit (0.20.3) the PATH lacks ~/.local/bin, so every reply stopped at its first sentence, with nothing heard and nothing on the speaker screens.

## 0.20.3

- On Kihon the reader runs in a systemd unit of its own: started from a thread's turn, it died with that turn, mid-reply.

## 0.20.2

- The buttons that run on Hisho's Core machine say `runs_on: core` (YAML read `on:` as true, so they still went to the sleeping workstation).

## 0.20.1

- No personal names or home addresses in the add-on (the store pin refused it, so the store stayed on 0.15.0).

## 0.20.0

- Keys and buttons work again on replies read on Home Assistant from Kihon (`forward ha`): those replies go through Kihon's own reader (a sentence at a time, as a workstation's `output: ha` does) instead of straight to Home Assistant, so pause, skip, stop and repeat have something to act on; a workstation with `output: HOST:ha` hands its keys to HOST's reader when it has nothing playing itself (mute and pause are kept the same on both).
- The reader runs without the voice venv when Home Assistant makes the speech (Kihon has none).

## 0.19.2

- `japanese_style` is "auto" by default: replies are rewritten into Japanese only while Hisho's live voice speaks Japanese (switching to an English voice kept getting Japanese text).

## 0.19.1

- With `japanese_style`, each Japanese sentence carries its English as ⟦...⟧ for the speaker screens (subtitles under the Japanese); the voice never says it.

## 0.19.0

- Setting `japanese_style` (off by default): a reply forwarded to Home Assistant is first rewritten by Claude into natural spoken Japanese in the voice persona's manner, with one mood for the whole reply, so a Japanese voice reads it like her instead of a word-for-word translation. Turn it off to read replies as they are.

## 0.18.3

- A reply forwarded to Home Assistant goes a sentence at a time, in order (joined into one clip there), like the reader's own Home Assistant voice: a long reply sent whole stopped after its first part.

## 0.18.2

- A reply forwarded to Home Assistant's read aloud speaker carries its thread's name, so speaker screens show whose reply it is (Hisho chat, a Hisho thread, a Claude thread).

## 0.18.1

- A Hisho chat or thread reply is said from a systemd unit of its own: the turn's unit stopped as the turn ended and took the half-started say with it, so nothing was heard.

## 0.18.0

- Replies in the Hisho chat (the dashboard's Projects page) and in Hisho threads are read aloud too, named "Hisho chat" or after the thread's project and title, with a link to their page. Hisho runs them as scripted Claude Code turns, which were skipped before.

## 0.17.1

- Quiet during karaoke also holds for 3 minutes after a song was last seen playing (the gap between songs, a busy or restarting Pi), so replies no longer slip in between songs.

## 0.17.0

- Quiet during karaoke: new setting quiet_while_playing (a PiKaraoke web address, e.g. http://192.0.2.10:5555). While it plays a song, replies forwarded to the readers are not read aloud (logged as quiet); paused or idle, reading works as before.

## 0.16.0

- Pause works with nothing playing too: replies that arrive while paused wait in the queue instead of starting, and resume (the pause key, the dashboard's Pause / resume) reads them all in order. Pausing before stepping out keeps every reply for later; mute still drops them. Reading something on purpose (the read key, Test) ends the pause. `status` shows `paused`.

## 0.15.0

- New option `screen_hides_reader` (on): when the voice plays on Home Assistant and a speaker there shows the words on its screen (its "When talking" is Read aloud), the reader window doesn't open by itself; its key still opens it. Asks Hisho's `home-assistant screens` (needs Hisho 9a36d64+).

## 0.14.4

- "From:" no longer reads out the rest of the assistant's note when it follows the thread's title on the same line ("Fix read aloud after Souko move (continued). This continues an older thread..."): the name stops at the title.

## 0.14.3

- Each sentence sent to Home Assistant carries the thread's name and its band colour (`--thread`, `--color`), so speaker screens can show "From: <thread>" in the right colour (needs the Hisho integration v1.26.3+ and Hisho's `say --thread/--color`). Text sent over ssh is now quoted.

## 0.14.2

- "From: <thread>" says the thread's title on claude.ai: the title the session gave it (rename_thread), else the one a thread listing showed for it. Every listed title is kept (thread-titles.json), so other threads on the machine are named too. Before, project threads were named by their first message.

## 0.14.1

- Each sentence sent to Home Assistant says whether the reply goes on (`--more`), so a short reply's start waits for the rest and plays as one clip instead of pausing after the first sentence (needs the Hisho integration v1.26.2+ and Hisho's `say --more`).

## 0.14.0

- On Home Assistant up to 8 sentences are queued ahead of the one playing, in order, so their speech is made while it plays and the integration (v1.25.0+) joins them into one continuous clip: no pause between sentences.

## 0.13.4

- A sentence asked again after no answer keeps its id, so Home Assistant (integration v1.24.2+) never says it twice, and the next sentence already waiting there is kept.

## 0.13.3

- A sentence Home Assistant could not say (restarting, or its voice not back yet) is tried again every few seconds for up to 90 s instead of being dropped.

## 0.13.2

- On Home Assistant the reader's highlight moves when the speaker starts each sentence, not when it is sent (needs the Hisho integration v1.23.2+).

## 0.13.1

- On Home Assistant the next sentence is sent while the current one plays, so it starts as soon as that one ends (shorter pause after each period).

## 0.13.0

- A thread's message is read the moment it is posted (PostToolUse hook: `post` here, `forward-post HOSTS` on another machine), not when the thread's turn ends; the Stop hook then leaves that thread alone. The installer adds the hook.

## 0.12.2

- Repeat (Super+Alt+R) works when replies are read on Home Assistant: forward remembers its HA target and repeat asks it to read the last reply again.
- New output `ha` / `HOST:ha`: the reader (window, queue, pause, skip, repeat, keys) stays on this workstation and each sentence plays on Home Assistant's read aloud speaker, sent and waited for; no voice engine runs here then.
- forward `A|B`: the first workstation that answers gets the reply, so only one reader reads it.

## 0.12.1

- forward target `HOST:ha` says the reply on Home Assistant's read aloud speaker through HOST's Hisho (for a machine without Home Assistant's login, e.g. a Kocho PC forwarding to Kihon).

## 0.12.0

- forward takes several targets (comma-separated), and `ha` reads the reply on Home Assistant's read aloud speaker through `hisho home-assistant say` (the Hisho integration's Read aloud option, v1.21.0+).

## 0.11.6

- Threads that speak through send_message to a shared channel (posted_to_shared_channel) are read too; messages only for the coordinator and progress checklists are not.

## 0.11.5

- The reader window no longer opens by itself while a fullscreen window (a game) has focus, so it can't take the mouse from the game. The voice still reads; open the window with its key.

## 0.11.4

- A project thread's post that was refused (and then sent again) is no longer read twice: posts whose tool call failed are skipped.
- New `output` setting (Speaker): a PipeWire output to always read on while it works, e.g. `dante_tx`, so an app that makes itself the default output (a game stream's virtual speaker) no longer takes the voice.

## 0.11.3

- A thread forwarded from a machine without the Claude desktop app (Kihon) opens on claude.ai again with Super+Alt+O / a click in the reader: its link comes from the running Claude Code's `~/.claude/sessions/<pid>.json` (bridgeSessionId).

## 0.11.2

- forward sends only replies meant for the person: a claude.ai project thread, or a session typed into in a terminal (CLAUDE_CODE_ENTRYPOINT cli). Scripted `claude -p` runs on that machine (Hisho rating mail, writing notes) are never read.

## 0.11.1

- 0.11.0 without a personal name in this changelog (the Souko image takes none).

## 0.11.0

- Replies from Claude threads on another machine are read on the workstation. `read_aloud.py forward HOST` is a Stop hook for that machine (Kihon): it sends the reply over ssh to `say-it --queue` on HOST and never holds Claude up (gives up after 4 s when HOST is off). Threads that ran on Kihon had no such hook, so Souko read nothing from them though nothing was muted.
- A claude.ai project thread is read from what it posted to the person that turn (post_message / post_widget text), not its own text, which the person never sees. A turn that posted nothing reads nothing. Other sessions are read as before.

## 0.10.1

- Replies start in about half a second on any computer. The calibration now keeps the fewest threads (still at most half the real cores) that make speech at least 5 times faster than it plays and a typical first sentence (about 15 words) in 0.6 s or less; when none does both, the one that starts soonest. 0.10.0 kept the fewest 3 times faster, which on Souko was 1 thread and a first sentence after about 1.5 s. The first-sentence time is kept in calibration.json and shown in Status. A calibration made by an older rule is redone (calibration.json `rule`).

## 0.10.0

- Reading no longer pauses by itself. Hisho's hourly code sync runs these tests on Souko, and a test that opens the thread found the real worker.pid and paused the real reading (SIGUSR1, with its log line swallowed), the "random" pauses seen on Souko (Nov 5 20:25:57 and 22:04:51). Every test now runs in a scratch state folder, checked by a test. Every pause and resume logs what asked for it with the pid and the processes it came from, and a paused marker made by anything else is logged as "paused by: unknown".
- The voice no longer makes the PC unusable while it reads. onnxruntime used every core and kept them busy-waiting (about 25 of 32 busy on Souko, 74 CPU-seconds for 14 s of speech, and the PC unusable). Now there is no busy-waiting on any computer, and the cores fit each one: on install and update the voice is timed silently (`read_aloud.py calibrate`, also redone when the processor, core count or onnxruntime changes) at 1, 2, 4 ... threads, up to half the real cores (hyperthreads not counted, only the CPUs the worker may use), and the fewest that make speech 3 times faster than it plays are kept in `~/.local/state/hisho/read-aloud/calibration.json`. New setting `cpu_threads`: `auto` (default) or a number that overrides it.
- A computer too slow for the voice (under 1.5 times faster than speech even at its best) is told so at install and in Status: "This computer is too slow for the local voice to read without gaps". Install doesn't fail.
- More than 3 "voice behind" gaps in a run move the next run up one step of threads (up to the cap), noted in calibration.json and the log.
- Low priority (`low_priority`, default on) is nice 10 and idle disk priority, set on the worker's autogroup too (with autogroup scheduling, on by default on Ubuntu and Omarchy, nice alone only ranks it against itself). Not nice 19: on a fully busy PC that starves the voice into gaps, and a process can't raise its priority back.
- A graphics card is used when onnxruntime offers one (CUDA, ROCm, DirectML, Core ML), the CPU after it; `use_gpu: no` keeps it on the CPU. onnxruntime-gpu isn't installed for you (a large download).
- Under 2 GB of free memory when reading starts is logged as a warning.
- Up to 4 sentences are made ahead of the one playing (was 2), and more than 0.3 s of silence because the next sentence wasn't made yet is logged ("voice behind: 0.8 s of silence before sentence 3 of 12 (240 characters)"), so a silence that isn't a pause can be explained afterwards.

## 0.9.3

- Every field on its setup form says in plain words what it is, and links to where to get it (addon.yaml `help:`, shown by Hisho's dashboard).

## 0.9.2

- A stalled player while PipeWire itself doesn't answer (Dante's driver blocking it, found testing 0.9.1 on Souko) now ends with "No working audio output" instead of trying the default output again every 10 seconds forever.

## 0.9.1

- `fallback_output` is optional: left empty (the default) it no longer stops install and update with "fallback_output is required".

## 0.9.0

- A dead audio output no longer hangs reading silently. Before playing, the outputs are read from PipeWire (pw-dump): when the default one is in error (Dante without its clock, say) the voice reads on another and says so once, e.g. "Dante output isn't working. Reading on Arctis Nova Pro Wireless instead." New setting `fallback_output` (a PipeWire node name) picks that output; empty picks a USB or Bluetooth headset before HDMI.
- Stall watchdog: audio is handed to the player in chunks, and a player that takes none for 4 seconds (not paused or skipping) is killed and the sentence said again on another output. With none working: "No working audio output", reading stops and the run (with what was waiting) stays for Repeat.
- No more leftover processes: stopping, finishing or skipping always reaps the player (a player on a dead output never ended, and the reader waited for it forever); Stop kills it too; the reader window's launcher no longer stays as <defunct>.
- Status (dashboard button, `say-it --status`) shows the output in use and why, and any output in error.
## 0.8.3

- Install works before Claude Code is installed (a new machine's first boot): ~/.claude is created for the Stop hook.

## 0.8.2

- README says what you need (addon.yaml you_need) and how to use it; the README check requires both.

## 0.8.1

- The reader never opens off-screen: after a reboot the monitors can come back arranged differently, and the saved spot was below every screen, so the window opened where it couldn't be seen. A spot off every screen is now replaced by the default (by the Claude app), a spot hanging off an edge is pulled back onto its monitor, and an off-screen spot is never saved.

## 0.8.0

- Skip (Super+Alt+J, or the dashboard's "Skip to the next reply"): ends the reply being read and goes straight to the next one waiting. The skipped reply stays in the run, so Repeat still has it. Skipping while paused goes on with the next reply.
- Stop no longer loses the replies that were waiting: they are added to the run, so Repeat reads them.

## 0.7.1

- Rename prompt stays on one line: a name longer than the window wrapped, and every Backspace left another copy of it on screen. Long names now scroll to their end.

## 0.7.0

- Rename a thread with Super+Alt+N: the reader comes forward with the thread's current name ready to edit at its bottom line; Enter saves, Esc cancels, Ctrl+U clears. Ctrl+N inside the reader does the same. The reader's hints show the rename key.

## 0.6.0

- Opening a thread uses one window: the same thread already open is brought forward (clicking the band to pause again and again no longer opens a tab each time); a different thread replaces that window.
- read-aloud.log names what paused or opened: the key by name ("Super+Alt+O key"), the band click, the dashboard, or for anything else the program that ran it.

## 0.5.1

- Moved out of Hisho into its own repository (hisho-addon-read-aloud); installed from the add-on store.

