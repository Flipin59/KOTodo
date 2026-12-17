# KOTodo

A small todo list for Windows that looks like a kitchen order rail. Each todo is a paper ticket hanging from the top of the screen, above your other windows. When you finish one, tear it off and it falls into a bin.

![Tickets hanging from a steel rail, with one torn off](screenshot.png)

## Run it

You need Windows and Python 3 with Tkinter, which the standard Python installer includes. It was built and tested with Python 3.13 on Windows 11. There is nothing else to install.

```
pythonw ticket.py
```

`pythonw` runs it without a console window. To start it with a double-click, make a shortcut whose target is the full path of `pythonw.exe`, followed by the full path of `ticket.py` in quotes. To start it with Windows, put that shortcut in the folder that opens when you press Win+R and enter `shell:startup`.

## Use it

- **Add a todo:** type on the yellow order pad and press Enter.
- **Finish a todo:** drag its ticket until it tears off, then let go. It falls into the bin. If you let go too early, it hangs there half torn. Grab it again to finish the job, or leave it and it mends itself after 5 seconds.
- **Edit a todo:** click its ticket. Press Enter or click elsewhere to keep the change, or Esc to drop it. The words you changed are scratched out, the new ones are written in, and the scratched part fades away.
- **Open the bin:** press F9, or click the button on the order pad. From there you can hang a ticket back up, or empty the bin for good.
- **Fold the row away:** click the rail or the open count, or press Esc. Do the same to unfold it.
- **Move the row:** drag the rail or the order pad left or right.
- **Quit:** right-click it and choose Quit.

With the keyboard, press Tab until you reach the tickets, pick one with the Left and Right arrows, and press Space to edit it or Delete to finish it.

## Change it

These settings are near the top of `ticket.py`. Restart the app after changing one.

- `VOLUME`: how loud the sounds are, from 0 (silent) to 1.
- `SCRAP_LIFE`: how many seconds the torn scrap stays on the rail.
- `GIVE, RIP`: how many pixels you must pull before a ticket starts to tear, and before it comes off.
- `HEAL_WAIT, MEND`: how many seconds a half-torn ticket waits before it mends, and how long mending takes.

## Your todos

Everything is saved in `todos.json`, next to `ticket.py`. Git ignores that file, so your list is never committed. If the file can't be read, the app renames it to `todos.bad-<number>.json`, starts a new list and hangs a ticket to tell you.

## Good to know

- F9 keeps its usual job in other programs, so pressing it there does both things.
- On some laptops F9 is a media key unless you hold Fn. Many have an Fn lock that changes this, often Fn+Esc.
- The row can't appear over games in exclusive fullscreen.
- It stays on the main screen.
- When the rail is full, tickets overlap. Hover over one to bring it to the front.

## Check it

```
python ticket.py --check
```

This tests saving, loading, upgrading old files, recovering from a broken one, and working out which words an edit changed. It prints `ok` if all is well. The window, animation and sounds have no automated tests.

## License

[MIT](LICENSE)
