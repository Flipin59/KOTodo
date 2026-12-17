"""Order Ticket: todos hang in a row from a slack rail at the top of the screen, one ticket each.

Click a ticket to edit it, and drag it off the rail to finish it. F9 opens the bin, to get one back.
Run with pythonw to hide the console. `python ticket.py --check` runs the self-check.
"""
import cmath
import contextlib
import ctypes
import json
import math
import random
import sys
import tempfile
import time
import tkinter as tk
import wave
import winsound
from array import array
from difflib import SequenceMatcher
from pathlib import Path
from tkinter import font, messagebox
from types import SimpleNamespace

FILE = Path(__file__).with_name("todos.json")
PAPER, PAD_PAPER, EDGE, INK, FADED, RED = "#fdf6e3", "#ffe9a8", "#d8cfb8", "#2b2b2b", "#6f6a5e", "#b3261e"
STEEL, DARK, SHINE, GOLD = "#9aa0a6", "#4a4e52", "#e8eaed", "#e0a100"
CLEAR = "#ff00fe"  # Windows makes this colour see-through and click-through
FONT, SMALL = ("Consolas", 11), ("Consolas", 9)
PAD, STUB, TICKET, GAP, MARGIN = 170, 90, 140, 6, 10
TEXT_TOP = 35  # where a ticket's text starts, below its time stamp
GIVE, RIP = 20, 120  # pixels of pull at which a ticket starts to tear, and at which it comes off
HEAL_WAIT, MEND = 5, 0.7  # seconds a half-torn ticket is left alone, and then takes to mend
STRIP = 320  # width of the window a loose ticket falls in
BIN_WIDTH, BIN_HEIGHT = 190, 100
FRAME = 15  # milliseconds
SCRAP_LIFE = 5  # seconds until the scrap a torn ticket leaves on the rail is gone
SCRATCH, WRITE, LINGER, FADE = 0.55, 0.4, 2.2, 0.8  # seconds: an edit is scratched out, rewritten, left, then faded
VOLUME = 0.35  # 0 is silent, 1 is as loud as it goes
RATE = 44100  # sound samples per second


def load(path):
    todos = []
    try:
        state = json.loads(path.read_text("utf-8"))

        def tickets(items):
            return [{"text": str(t["text"]), "at": str(t["at"])} for t in items]

        # files from before the bin existed mark finished todos "done" instead
        done = [t for t in state["todos"] if t.get("done")]
        return {
            "todos": tickets(t for t in state["todos"] if not t.get("done")),
            "trash": tickets(state.get("trash", []) + done),
            "x": int(state["x"]),
            "folded": bool(state["folded"]),
        }
    except FileNotFoundError:
        pass
    except (ValueError, KeyError, TypeError, AttributeError):
        bad = path.with_name(f"todos.bad-{time.time_ns()}.json")
        path.replace(bad)
        todos = [{"text": f"Old list was unreadable, kept as {bad.name}", "at": ""}]
    return {"todos": todos, "trash": [], "x": 500, "folded": False}


def save(path, state):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), "utf-8")
    tmp.replace(path)


def correct(old, new):
    """Compare two texts word by word: (kind, word) pairs, with new words right after the old ones they replace."""
    old, new, words = old.split(), new.split(), []
    for kind, a, b, c, d in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if kind == "equal":
            words += [("kept", word) for word in old[a:b]]
        else:
            words += [("old", word) for word in old[a:b]] + [("new", word) for word in new[c:d]]
    return words


def clamp(part):
    return max(0, min(1, part))


def smooth(part):
    part = clamp(part)
    return part * part * (3 - 2 * part)


def blend(colour, other, part):
    """Mix two #rrggbb colours; part 0 is all `colour`, part 1 is all `other`."""
    pairs = ((int(colour[i:i + 2], 16), int(other[i:i + 2], 16)) for i in (1, 3, 5))
    return "#" + "".join(f"{round(a + (b - a) * part):02x}" for a, b in pairs)


def rip_sound(seconds):
    """Paper tearing: a run of tiny noise bursts, like fibres snapping, that speeds up and dies away."""
    samples, total = [], int(RATE * seconds)
    rough = soft = low = snap = wait = 0
    for i in range(total):
        part = i / total
        if wait <= 0:
            snap, wait = random.random() ** 2, RATE * random.uniform(0.001, 0.006 - 0.004 * part)
        wait -= 1
        snap *= 0.99
        rough += 0.5 * (random.uniform(-1, 1) - rough)
        soft += 0.5 * (rough - soft)  # twice smoothed, to take the hiss off the noise
        low += 0.08 * (soft - low)  # and this, subtracted, takes the rumble out
        samples.append((soft - low) * (0.12 + snap) * min(1, part * 12) * (1 - part) ** 0.7)
    return samples


def landing_sound():
    """Paper dropping into a metal bin: a soft thump, some rustle and a faint ring.

    The thump is at 190 Hz because laptop speakers barely play anything lower.
    """
    samples = []
    for i in range(int(RATE * 0.4)):
        t = i / RATE
        ring = sum(math.sin(math.tau * pitch * t) for pitch in (410, 667, 1130)) * math.exp(-14 * t)
        samples.append(math.sin(math.tau * 190 * t) * math.exp(-28 * t) + 0.2 * ring
                       + 0.4 * random.uniform(-1, 1) * math.exp(-22 * t))
    return samples


def clip_sound():
    """A steel clip: a light click as it opens, then a louder snap as it bites the paper."""
    samples = []
    for i in range(int(RATE * 0.22)):
        level = 0
        for start, loud in ((0, 0.4), (0.075, 1)):
            t = i / RATE - start
            if t >= 0:
                ring = sum(math.sin(math.tau * pitch * t) for pitch in (1250, 2130, 3470)) * math.exp(-55 * t)
                level += loud * (0.3 * ring + random.uniform(-1, 1) * math.exp(-350 * t))
        samples.append(level)
    return samples


def scratch_sound():
    """A pen scribbling on paper: a run of quick strokes, each one a swell of scratchy noise."""
    samples, total = [], int(RATE * SCRATCH)
    rough = soft = low = 0
    for i in range(total):
        part = i / total
        rough += 0.5 * (random.uniform(-1, 1) - rough)
        soft += 0.5 * (rough - soft)
        low += 0.15 * (soft - low)
        stroke = abs(math.sin(math.pi * 8 * part)) ** 0.7
        samples.append((soft - low) * (0.08 + stroke) * min(1, part * 20, (1 - part) * 12))
    return samples


def chime_sound():
    """Something mending by magic: four soft notes going up."""
    samples = []
    for i in range(int(RATE * 0.9)):
        level = 0
        for n, pitch in enumerate((1047, 1319, 1568, 2093)):
            t = i / RATE - 0.08 * n
            if t >= 0:
                level += math.sin(math.tau * pitch * t) * math.exp(-7 * t) * min(1, t * 200)
        samples.append(level)
    return samples


def save_sound(name, samples):
    """Windows only plays a sound in the background from a file, so each one goes in the temp folder."""
    path = Path(tempfile.gettempdir(), f"order-ticket-{name}.wav")
    loudest = max(map(abs, samples))
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(array("h", [int(32767 * VOLUME * s / loudest) for s in samples]).tobytes())
    return str(path)


def play(path):
    with contextlib.suppress(RuntimeError):  # no speakers is no reason to stop
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)


def overlay(window):
    """Make a window borderless, above everything, and see-through wherever it is CLEAR."""
    window.overrideredirect(True)
    window.attributes("-topmost", True, "-transparentcolor", CLEAR)
    window.config(bg=CLEAR)
    return window


def tear_line(from_left):
    """How far below the rail a tear runs, every 5 pixels across a ticket: ragged, and deepest where it starts.

    It has to stay above the time stamp, or the stamp would hang in the air.
    """
    line = [random.uniform(8, 17) + 2 * max(0, 5 - i) for i in range(TICKET // 5 + 1)]
    return line if from_left else line[::-1]


def draw_paper(canvas, centre, width, height, colour, top, angle=0, outline=EDGE):
    """Draw a slip with a torn bottom. `top` lists how far its top edge dips, from left to right.

    Returns the function that turns a point on the slip into a point on the canvas.
    """
    turn = cmath.rect(1, math.radians(angle))

    def at(x, y):
        point = centre + complex(x, y) * turn
        return point.real, point.imag

    teeth = width // 5
    shape = [at(width * (i / (len(top) - 1) - 0.5), dip - height / 2) for i, dip in enumerate(top)]
    shape += [at(width * (0.5 - i / teeth), height / 2 - (0 if i % 2 else 7)) for i in range(teeth + 1)]
    canvas.create_polygon(shape, fill=colour, outline=outline, tags="paint")
    return at


def draw_ticket(canvas, centre, height, todo, top, angle=0, outline=EDGE, font=FONT, ink=INK):
    at = draw_paper(canvas, centre, TICKET, height, PAPER, top, angle, outline)
    canvas.create_text(at(0, 24 - height / 2), text=todo["at"], fill=RED, font=SMALL, angle=-angle, tags="paint")
    canvas.create_text(at(8 - TICKET / 2, TEXT_TOP - height / 2), text=todo["text"], fill=ink, font=font,
                       angle=-angle, width=TICKET - 16, anchor="nw", tags="paint")


def draw_bin_back(canvas, x, rim):
    canvas.create_oval(x - BIN_WIDTH / 2, rim - 9, x + BIN_WIDTH / 2, rim + 9, fill=DARK, outline=STEEL, width=3,
                       tags="paint")


def draw_bin_front(canvas, x, rim):
    lip = [(x + BIN_WIDTH / 2 * math.cos(a * math.pi / 12), rim + 9 * math.sin(a * math.pi / 12)) for a in range(13)]
    canvas.create_polygon(lip, x - 74, rim + BIN_HEIGHT, x + 74, rim + BIN_HEIGHT, fill=STEEL, outline=DARK, tags="paint")
    for i in range(-2, 3):
        canvas.create_line(x + i * 33, rim + 18, x + i * 27, rim + BIN_HEIGHT - 8, fill="#7c8288", width=3, tags="paint")
    canvas.create_line(lip, fill=SHINE, width=4, tags="paint")


class LooseTicket:
    """A ticket off the rail, in its own see-through strip so the app never covers the whole screen."""

    def __init__(self, root, slip, x, y, landing):
        self.slip, self.landing = slip, landing
        self.lean = -1 if slip.from_left else 1  # the side that tore first hangs lower
        self.window = overlay(tk.Toplevel(root))
        self.floor = root.winfo_screenheight()
        self.canvas = tk.Canvas(self.window, width=STRIP, height=self.floor, bg=CLEAR, highlightthickness=0)
        self.canvas.pack()
        self.move(x, y)

    def move(self, x, y):
        self.y = y
        self.window.geometry(f"+{int(x - STRIP / 2)}+0")
        self.paint(0, y, 6 * self.lean, self.floor + 12)

    def paint(self, sway, y, angle, rim):
        self.canvas.delete("paint")
        draw_bin_back(self.canvas, STRIP / 2, rim)
        if y is not None:
            draw_ticket(self.canvas, complex(STRIP / 2 + sway, y), self.slip.height, self.slip.todo,
                        self.slip.tear, angle, font=(*FONT, "overstrike"), ink=FADED)
        draw_bin_front(self.canvas, STRIP / 2, rim)

    def drop(self):
        self.distance = max(0, self.floor - BIN_HEIGHT + 14 + self.slip.height / 2 - self.y)
        self.fall_time = max(0.5, math.sqrt(2 * self.distance / 1800))
        self.began = time.perf_counter()
        self.fall()

    def fall(self):
        t = time.perf_counter() - self.began
        part = t / self.fall_time
        landed = max(0, t - self.fall_time)
        if landed and self.landing:
            play(self.landing)
            self.landing = None
        if landed > 0.8:
            self.window.destroy()
            return

        up = smooth(t / 0.35) - smooth((landed - 0.4) / 0.35)
        thud = 8 * math.exp(-9 * landed) * math.sin(35 * landed)
        calm = max(0, 1 - part)  # the swaying dies out so the ticket goes in straight
        self.paint(45 * self.lean * calm * math.sin(6 * t), self.y + self.distance * part**2 if part < 1 else None,
                   20 * self.lean * calm * math.sin(6 * t + 0.3), self.floor + 12 - (BIN_HEIGHT + 12) * up + thud)
        self.window.after(FRAME, self.fall)


class Rail:
    def __init__(self):
        state = load(FILE)
        self.trash, self.x, self.folded = state["trash"], state["x"], state["folded"]
        self.slips, self.hot, self.held, self.loose, self.pressed = [], None, None, None, False
        self.dent, self.dent_x, self.pluck, self.plucked, self.frame = 0, 1, 0, 0, None
        self.left, self.length, self.bin_window = self.x, STUB, None
        self.rip, self.landing = save_sound("rip", rip_sound(0.34)), save_sound("landing", landing_sound())
        self.clip, self.scratch = save_sound("clip", clip_sound()), save_sound("scratch", scratch_sound())
        self.nick, self.chime = save_sound("nick", rip_sound(0.12)), save_sound("chime", chime_sound())
        self.editing = None

        root = self.root = overlay(tk.Tk())
        root.title("Order Ticket")
        # pythonw has no console, so a failed save would otherwise be silent
        root.report_callback_exception = lambda kind, err, tb: messagebox.showerror("Order Ticket", f"{kind.__name__}: {err}")
        self.screen = root.winfo_screenwidth()
        root.geometry("+0+0")
        self.font = font.Font(root=root, font=FONT)
        board = self.board = tk.Canvas(root, width=self.screen, bg=CLEAR, highlightthickness=0, takefocus=1)
        board.pack()
        self.entry = tk.Entry(board, bg="white", fg=INK, font=FONT, relief="solid", bd=1)
        self.bin_button = tk.Button(board, command=self.toggle_bin, bg=PAD_PAPER, fg=RED, activebackground=PAD_PAPER,
                                    font=SMALL, relief="flat", bd=0, highlightthickness=1, cursor="hand2")
        board.create_window(0, 0, window=self.entry, width=PAD - 18, tags=("form", "entry"))
        board.create_window(0, 0, window=self.bin_button, width=PAD - 18, tags=("form", "bin"))

        self.menu = tk.Menu(root, tearoff=0)
        root.bind("<Button-3>", self.show_menu)
        root.bind("<Escape>", self.fold)
        # borderless windows do not take keyboard focus on click by themselves
        root.bind("<Button-1>", lambda e: e.widget.focus_force())
        self.entry.bind("<Return>", self.add)
        board.bind("<ButtonPress-1>", self.press)
        # the first click opened the text box, and the second one must not close it again
        board.bind("<Double-ButtonPress-1>", lambda e: "break")
        board.bind("<B1-Motion>", self.drag)
        board.bind("<ButtonRelease-1>", self.release)
        board.bind("<Motion>", self.hover)
        board.bind("<Leave>", self.hover)
        board.bind("<Left>", lambda e: self.step(-1))
        board.bind("<Right>", lambda e: self.step(1))
        for key in ("<space>", "<Return>", "<F2>"):
            board.bind(key, lambda e: self.hot and self.edit(self.hot))
        board.bind("<Delete>", lambda e: self.hot and self.tear(self.hot).drop())

        for todo in state["todos"]:
            self.hang(todo)
        self.settle()
        self.keys = ctypes.WinDLL("user32")
        self.watch_f9()

    # --- layout -------------------------------------------------------------------------------

    def measure(self, text):
        """How tall a ticket has to be for this text."""
        item = self.board.create_text(0, 0, text=text, font=FONT, width=TICKET - 16, anchor="nw")
        _, top, _, bottom = self.board.bbox(item)
        self.board.delete(item)
        return TEXT_TOP + bottom - top + 14

    def hang(self, todo):
        tall = self.measure(todo["text"])
        self.slips.append(SimpleNamespace(todo=todo, height=tall, tall=tall, x=self.length, edit=None,
                                          tear=None, torn_at=None, from_left=True, rip=0, heal_at=None, mend=0))

    def open_slips(self):
        """The tickets still hanging, without the scraps that torn ones left behind."""
        return [slip for slip in self.slips if not slip.torn_at]

    def homes(self):
        """Where each ticket belongs along the rail. A full rail overlaps them; hovering brings one to the front."""
        room = self.screen - 2 * MARGIN - PAD - GAP - TICKET
        step = min(TICKET + GAP, room / max(1, len(self.slips) - 1))
        return [PAD + GAP + i * step for i in range(len(self.slips))]

    def full_length(self):
        if self.folded:
            return STUB
        return self.homes()[-1] + TICKET if self.slips else PAD

    def place(self, x):
        self.x = int(max(MARGIN, min(x, self.screen - MARGIN - self.full_length())))

    def settle(self):
        self.place(self.x)
        self.board.config(height=max([360] + [slip.tall + 110 for slip in self.slips]))
        self.board.itemconfig("form", state="hidden" if self.folded else "normal")
        self.bin_button.config(text=f"F9: BIN ({len(self.trash)})")
        if self.bin_window:
            self.fill_bin()
        self.animate()

    def changed(self):
        save(FILE, {"todos": [s.todo for s in self.open_slips()], "trash": self.trash, "x": self.x, "folded": self.folded})
        self.settle()

    # --- drawing ------------------------------------------------------------------------------

    def rail_y(self, x):
        """Height of the rail at x: it sags in the middle, and dips further where a ticket is pulled."""
        part = clamp(x / self.length)
        peak = max(1, min(self.length - 1, self.dent_x)) / self.length
        near = part / peak if part < peak else (1 - part) / (1 - peak)
        return 13 + min(16, self.length * 0.016) * 4 * part * (1 - part) + self.dent * math.sin(math.pi / 2 * near)

    def top_edge(self, x, width):
        middle = self.rail_y(x + width / 2)
        return [self.rail_y(x) - middle, 0, self.rail_y(x + width) - middle]

    def crumbling(self, slip):
        """What is left of a torn ticket's scrap: each bit shrinks away in its own time."""
        age = (time.perf_counter() - slip.torn_at) / SCRAP_LIFE
        return [depth * clamp(1 - (age - start) / 0.4) for depth, start in zip(slip.tear, slip.crumble)]

    def draw_scrap(self, slip, depths):
        along = [slip.x + 5 * i for i in range(len(depths))]
        shape = [(self.left + x, self.rail_y(x) + depth) for x, depth in zip(along, depths)]
        shape += [(self.left + x, self.rail_y(x)) for x in reversed(along)]
        self.board.create_polygon(shape, fill=PAPER, outline=EDGE, tags="paint")

    def half_torn(self, slip, centre):
        """A ticket that hangs by the part still attached: its centre, angle, top edge, and the scrap above the tear."""
        gone = slip.rip * TICKET
        hinge = gone if slip.from_left else TICKET - gone
        angle = -22 * slip.rip if slip.from_left else 22 * slip.rip
        slope, top = math.tan(math.radians(angle)), self.rail_y(slip.x + TICKET / 2)
        edge, scrap = [], []
        for i, depth in enumerate(slip.tear):
            x = 5 * i
            torn = x < hinge if slip.from_left else x > hinge
            scrap.append(depth if torn else 0)
            # where it still holds, the edge is cut so that it stays level with the rail as the ticket turns
            edge.append(self.rail_y(slip.x + x) - top + (depth if torn else (hinge - x) * slope))
        pivot = complex(self.left + slip.x + hinge, self.rail_y(slip.x + hinge))
        return pivot + (centre - pivot) * cmath.rect(1, math.radians(angle)), angle, edge, scrap

    def draw_sparkles(self, slip):
        for i in range(5):
            size = 8 * math.sin(math.pi * clamp(2 * slip.mend - 0.2 * i))
            along = slip.x + 14 + 28 * i
            x, y = self.left + along, self.rail_y(along) + (13 if i % 2 else 22)
            if size > 1:
                self.board.create_polygon([(x + math.sin(a * math.pi / 4) * size * (0.3 if a % 2 else 1),
                                            y + math.cos(a * math.pi / 4) * size * (0.3 if a % 2 else 1)) for a in range(8)],
                                          fill=GOLD, tags="paint")

    def set_words(self, words):
        """Place words line by line, the way the canvas wraps text. Returns the height they take up."""
        x = y = 0
        for word in words:
            if x and x + word.width > TICKET - 16:
                x, y = 0, y + self.font.metrics("linespace")
            word.x, word.y = x, y
            x += word.width + self.font.measure(" ")
        return y + self.font.metrics("linespace")

    def draw_edit(self, edit, x, y):
        """An edited ticket: old words get scratched out, new ones written in, then the scratched part fades."""
        t = time.perf_counter() - edit.began
        written = clamp((t - SCRATCH) / WRITE)
        gone = clamp((t - LINGER) / FADE)
        words = [word for word in edit.words if word.kind != "new" or written]
        self.set_words(words)
        strokes = round(clamp(t / SCRATCH) * sum(len(word.scribble) for word in words))
        letters = round(written * sum(len(word.text) for word in words if word.kind == "new"))
        for word in words:
            text, ink = word.text, INK
            if word.kind == "new":
                text, letters = text[:letters], max(0, letters - len(text))
            elif word.kind == "old":
                ink = blend(FADED, PAPER, gone)
            self.board.create_text(x + word.x, y + word.y, text=text, fill=ink, font=FONT, anchor="nw", tags="paint")
            scribble, strokes = word.scribble[:strokes], max(0, strokes - len(word.scribble))
            if len(scribble) > 1:
                self.board.create_line([(x + word.x + a, y + word.y + b) for a, b in scribble],
                                       fill=blend(INK, PAPER, gone), width=2, tags="paint")

    def draw(self):
        board, left = self.board, self.left
        board.delete("paint")
        if not self.folded:
            front = self.editing or self.held or self.hot
            for slip in sorted(self.slips, key=lambda s: (s is front, s.rip > 0)):
                if slip.torn_at:
                    self.draw_scrap(slip, self.crumbling(slip))
                    continue
                middle = slip.x + TICKET / 2
                top = self.rail_y(middle)
                busy = slip.edit or slip is self.editing
                centre, angle, edge = complex(left + middle, top + slip.height / 2), 0, self.top_edge(slip.x, TICKET)
                if slip.rip:
                    centre, angle, edge, scrap = self.half_torn(slip, centre)
                draw_ticket(board, centre, slip.height, {**slip.todo, "text": ""} if busy else slip.todo, edge, angle,
                            outline=INK if slip is front else EDGE)
                if slip.rip:
                    self.draw_scrap(slip, scrap)
                if slip.mend:
                    self.draw_sparkles(slip)
                if slip.edit:
                    self.draw_edit(slip.edit, left + slip.x + 8, top + TEXT_TOP)
                elif busy:
                    board.coords("editor", left + slip.x + 7, top + TEXT_TOP - 1)

        width, height = (STUB, 40) if self.folded else (PAD, 108)
        x, y = left + width / 2, self.rail_y(width / 2)
        draw_paper(board, complex(x, y + height / 2), width, height, PAD_PAPER, self.top_edge(0, width))
        board.create_text(x, y + 20, text=f"{len(self.open_slips())} OPEN", fill=RED, font=(*FONT, "bold"), tags="paint")
        if not self.folded:
            board.create_text(x, y + 40, text="NEW ORDER, THEN ENTER", fill=FADED, font=SMALL, tags="paint")
            board.coords("entry", x, y + 60)
            board.coords("bin", x, y + 85)

        for end in (left, left + self.length):  # brackets that hold the rail to the top of the screen
            board.create_rectangle(end - 5, 0, end + 5, 20, fill=DARK, outline=INK, tags="paint")
        stops = [self.length * i / 60 for i in range(61)]
        for lift, thick, colour in ((0, 10, DARK), (1, 7, STEEL), (2.5, 2, SHINE)):
            bar = [(left + stop, self.rail_y(stop) - lift) for stop in stops]
            board.create_line(bar, fill=colour, width=thick, capstyle="round", tags="paint")
        for end in (left, left + self.length):
            board.create_oval(end - 3, 9, end + 3, 15, fill=SHINE, outline=DARK, tags="paint")

    def twang(self, size, x):
        self.pluck, self.dent_x, self.plucked = size, x, time.perf_counter()
        self.animate()

    def animate(self):
        if self.frame is None:
            self.tick()

    def tick(self):
        """Draw frames until the tickets and the rail have come to rest."""
        moving = False

        def ease(now, goal):
            nonlocal moving
            if abs(goal - now) < 0.5:
                return goal
            moving = True
            return now + (goal - now) * 0.22

        self.slips = [s for s in self.slips if not s.torn_at or time.perf_counter() - s.torn_at < SCRAP_LIFE]
        self.left, self.length = ease(self.left, self.x), ease(self.length, self.full_length())
        for slip, home in zip(self.slips, self.homes()):
            slip.x = ease(slip.x, home)
            if slip.edit and time.perf_counter() > slip.edit.ends:
                slip.edit, slip.tall = None, self.measure(slip.todo["text"])
            slip.height = ease(slip.height, slip.tall)
            if slip.heal_at and time.perf_counter() > slip.heal_at:
                if not slip.mend:
                    play(self.chime)
                slip.mend = clamp((time.perf_counter() - slip.heal_at) / MEND)
                slip.rip = slip.ripped * (1 - smooth(slip.mend))
                if slip.mend == 1:
                    self.make_whole(slip)
            moving = moving or bool(slip.edit or slip.mend)
        if not self.held:
            t = time.perf_counter() - self.plucked
            swing = self.pluck * math.exp(-5 * t)
            self.dent = swing * math.cos(24 * t) if swing > 0.4 else 0
            moving = moving or swing > 0.4
        self.draw()
        if moving:
            self.frame = self.root.after(FRAME, self.tick)
        elif any(slip.torn_at or slip.heal_at for slip in self.slips):
            self.frame = self.root.after(4 * FRAME, self.tick)  # crumbling and waiting to mend need fewer frames
        else:
            self.frame = None

    # --- using it -----------------------------------------------------------------------------

    def clip_on(self, todo):
        self.hang(todo)
        self.changed()
        play(self.clip)
        self.twang(8, self.full_length() - TICKET / 2)

    def add(self, _event):
        text = " ".join(self.entry.get().split())
        if text:
            self.entry.delete(0, "end")
            self.clip_on({"text": text, "at": time.strftime("%d %b %H:%M").upper()})

    def start_tear(self, slip, from_left):
        slip.edit, slip.tall = None, self.measure(slip.todo["text"])
        slip.height = slip.tall
        slip.from_left, slip.tear = from_left, tear_line(from_left)

    def make_whole(self, slip):
        slip.tear, slip.rip, slip.heal_at, slip.mend = None, 0, None, 0

    def tear(self, slip):
        """Finish a todo: it is in the bin from here on, whatever the animation does."""
        middle = slip.x + TICKET / 2
        if not slip.tear:
            self.start_tear(slip, random.random() < 0.5)
        slip.torn_at = time.perf_counter()
        slip.crumble = [random.uniform(0.15, 0.6) for _ in slip.tear]
        loose = LooseTicket(self.root, slip, self.left + middle, self.rail_y(middle) + slip.height / 2,
                            self.landing)
        play(self.rip)
        self.trash.append(slip.todo)
        self.hot = None
        self.changed()
        self.twang(max(14, self.dent), middle)
        return loose

    def edit(self, slip):
        """Open a text box on the ticket. Enter or clicking elsewhere keeps the change, Esc drops it."""
        if slip is self.editing:
            return
        self.finish_edit()
        self.editing, slip.edit = slip, None
        self.make_whole(slip)
        box = self.editor = tk.Text(self.board, font=FONT, wrap="word", bg="white", fg=INK, bd=0, padx=1, pady=0,
                                    highlightthickness=1, highlightbackground=INK, highlightcolor=INK, undo=True)
        box.insert("1.0", slip.todo["text"])
        self.board.create_window(0, 0, window=box, anchor="nw", width=TICKET - 14, tags="editor")

        def fit(_event=None):
            slip.tall = self.measure(box.get("1.0", "end")) + 4
            self.board.itemconfig("editor", height=slip.tall - TEXT_TOP - 12)
            self.settle()

        def close(keep):
            self.finish_edit(keep)
            self.board.focus_force()
            return "break"  # or Enter would add a line, and Esc would fold the row

        box.bind("<KeyRelease>", fit)
        box.bind("<Return>", lambda e: close(True))
        box.bind("<Escape>", lambda e: close(False))
        box.bind("<FocusOut>", lambda e: self.finish_edit())
        fit()
        self.draw()
        box.focus_force()

    def finish_edit(self, keep=True):
        slip, self.editing = self.editing, None
        if not slip:
            return
        old, new = slip.todo["text"], " ".join(self.editor.get("1.0", "end").split())
        self.board.delete("editor")
        self.editor.destroy()
        slip.tall = self.measure(old)
        if keep and new and new != old:
            slip.todo["text"] = new
            self.show_correction(slip, old, new)
        self.changed()

    def show_correction(self, slip, old, new):
        words, room, line = [], TICKET - 16, self.font.metrics("linespace")
        for kind, text in correct(old, new):
            while text:
                cut = len(text)
                while cut > 1 and self.font.measure(text[:cut]) > room:  # a word wider than the ticket is split
                    cut -= 1
                width = self.font.measure(text[:cut])
                scribble = [(min(width, 3 * i) + random.uniform(-1, 1), line * (0.8 if i % 2 else 0.25) + random.uniform(-2, 2))
                            for i in range(width // 3 + 2)] if kind == "old" else []
                words.append(SimpleNamespace(kind=kind, text=text[:cut], width=width, scribble=scribble))
                text = text[cut:]
        now = time.perf_counter()
        if any(word.kind == "old" for word in words):
            slip.edit = SimpleNamespace(words=words, began=now, ends=now + LINGER + FADE)
            play(self.scratch)
        else:  # only added to, so there is nothing to scratch out
            slip.edit = SimpleNamespace(words=words, began=now - SCRATCH, ends=now + WRITE)
        # room for the old and the new words together, until the old ones are gone
        slip.tall = max(slip.tall, TEXT_TOP + self.set_words(words) + 14, self.measure(new))

    def show_menu(self, event):
        slip = self.ticket_at(event.x_root, event.y_root)
        self.menu.delete(0, "end")
        if slip:
            self.menu.add_command(label="Edit", command=lambda: self.edit(slip))
        self.menu.add_command(label="Quit", command=self.quit)
        self.menu.tk_popup(event.x_root, event.y_root)

    def quit(self):
        self.finish_edit()
        self.root.destroy()

    def fold(self, _event=None):
        self.finish_edit()
        self.folded = not self.folded
        self.slips, self.held = self.open_slips(), None
        for slip in self.slips:
            self.make_whole(slip)
            slip.x = 0  # they slide out from behind the order pad
        self.changed()
        if not self.folded:
            self.entry.focus_force()

    def ticket_at(self, x, y):
        if not self.folded:
            for slip in reversed(self.slips):  # later tickets lie on top
                along = x - self.left - slip.x
                if not slip.torn_at and 0 <= along <= TICKET and 6 < y - self.rail_y(slip.x + along) < slip.height:
                    return slip
        return None

    def hover(self, event):
        slip = self.ticket_at(event.x, event.y)
        if slip is not self.hot:
            self.hot = slip
            self.draw()
        self.board.config(cursor="hand2")

    def step(self, by):
        slips = self.open_slips()
        if slips and not self.folded:
            at = slips.index(self.hot) + by if self.hot else 0
            self.hot = slips[at % len(slips)]
            self.draw()

    def press(self, event):
        edited, slip = self.editing, self.ticket_at(event.x, event.y)
        self.finish_edit()
        if edited and slip is edited:  # a click beside the text box only ends the edit
            return
        self.pressed, self.moved, self.grab = True, False, (event.x_root, event.y_root, self.x)
        self.held = slip
        if slip:
            slip.heal_at, slip.mend, self.ripped_before = None, 0, slip.rip

    def drag(self, event):
        if not self.pressed:
            return
        across, down = event.x_root - self.grab[0], event.y_root - self.grab[1]
        pull = math.hypot(across, down)
        self.moved = self.moved or pull > 4
        if self.loose:
            self.loose.move(event.x_root + self.grip[0], event.y_root + self.grip[1])
        elif self.held and pull > RIP:
            middle = self.held.x + TICKET / 2
            self.grip = self.left + middle - self.grab[0], self.rail_y(middle) - self.dent + self.held.height / 2 - self.grab[1]
            self.loose, self.held = self.tear(self.held), None
            self.loose.move(event.x_root + self.grip[0], event.y_root + self.grip[1])
        elif self.held and self.moved:
            slip = self.held
            if pull > GIVE:
                if not slip.tear:
                    self.start_tear(slip, self.grab[0] < self.left + slip.x + TICKET / 2)
                # pulling on tears further from where it was, and letting up never closes it
                rip = max(slip.rip, self.ripped_before + (1 - self.ripped_before) * (pull - GIVE) / (RIP - GIVE))
                if int(rip * 5) > int(slip.rip * 5) or not slip.rip:
                    play(self.nick)
                slip.rip = rip
            self.dent, self.dent_x = 20 * clamp(pull / 40) * (1 - slip.rip / 2), slip.x + TICKET / 2
            self.draw()
        elif self.moved:
            self.place(self.grab[2] + across)
            self.left = self.x
            self.draw()

    def release(self, event):
        if not self.pressed:
            return
        held, loose = self.held, self.loose
        self.pressed, self.held, self.loose = False, None, None
        if loose:
            loose.drop()
        elif held and self.moved:
            if held.rip:  # let go too early, so it hangs there until it mends
                held.ripped, held.heal_at = held.rip, time.perf_counter() + HEAL_WAIT
            self.twang(self.dent, self.dent_x)
        elif held:
            self.edit(held)
        elif self.moved:
            self.changed()
        elif event.y < self.rail_y(event.x - self.left) + 30:
            self.fold()
        else:
            self.entry.focus_force()

    # --- the bin ------------------------------------------------------------------------------

    def watch_f9(self, was_down=True):
        # only looks at the key, so F9 keeps working in other programs too
        down = bool(self.keys.GetAsyncKeyState(0x78) & 0x8001)
        if down and not was_down:
            self.toggle_bin()
        self.root.after(40, self.watch_f9, down)

    def toggle_bin(self, _event=None):
        if self.bin_window:
            self.bin_window.destroy()
            self.bin_window = None
            return
        in_use = self.root.focus_displayof()
        window = self.bin_window = overlay(tk.Toplevel(self.root))
        note = tk.Frame(window, bg=PAPER, padx=10, pady=8, highlightthickness=1, highlightbackground=EDGE)
        note.pack()
        self.bin_title = tk.Label(note, bg=PAPER, fg=RED, font=(*FONT, "bold"))
        self.bin_title.pack()
        shelf = tk.Frame(note, bg=PAPER)
        shelf.pack(pady=6)
        self.bin_list = tk.Listbox(shelf, width=52, height=8, font=FONT, bg="white", fg=INK, relief="solid", bd=1,
                                   selectbackground=PAD_PAPER, selectforeground=INK)
        self.bin_list.pack(side="left")
        scroll = tk.Scrollbar(shelf, command=self.bin_list.yview)
        scroll.pack(side="left", fill="y")
        self.bin_list.config(yscrollcommand=scroll.set)
        for label, action in (("HANG IT BACK UP", self.put_back), ("EMPTY THE BIN", self.empty_bin), ("CLOSE", self.toggle_bin)):
            tk.Button(note, text=label, command=action, bg=PAPER, fg=RED, activebackground=PAPER, font=SMALL,
                      relief="flat", highlightthickness=1, cursor="hand2").pack(side="left", expand=True)
        picture = tk.Canvas(window, width=BIN_WIDTH + 10, height=BIN_HEIGHT + 14, bg=CLEAR, highlightthickness=0)
        picture.pack()
        draw_bin_back(picture, BIN_WIDTH / 2 + 5, 12)
        draw_bin_front(picture, BIN_WIDTH / 2 + 5, 12)

        window.bind("<Button-1>", lambda e: e.widget.focus_force())
        window.bind("<Escape>", self.toggle_bin)
        self.bin_list.bind("<Double-Button-1>", self.put_back)
        self.bin_list.bind("<Return>", self.put_back)
        self.fill_bin()
        window.update_idletasks()
        window.geometry(f"+{(self.screen - window.winfo_reqwidth()) // 2}+{self.root.winfo_screenheight() - window.winfo_reqheight()}")
        if in_use:  # pressed from another program, F9 must not steal what is being typed there
            self.bin_list.focus_force()

    def fill_bin(self):
        self.bin_title.config(text=f"{len(self.trash)} IN THE BIN" if self.trash else "THE BIN IS EMPTY")
        self.bin_list.delete(0, "end")
        for todo in reversed(self.trash):
            self.bin_list.insert("end", f"{todo['at']}  {todo['text']}")
        self.bin_list.selection_set(0)

    def put_back(self, _event=None):
        chosen = self.bin_list.curselection()
        if chosen:
            self.clip_on(self.trash.pop(-1 - chosen[0]))

    def empty_bin(self):
        if self.trash and messagebox.askyesno("Order Ticket", f"Delete {len(self.trash)} finished todos for good?",
                                              parent=self.bin_window):
            self.trash.clear()
            self.changed()


def main():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW(None, False, "order-ticket")
    if ctypes.get_last_error() != 183:  # already exists: a second copy would overwrite the first one's todos
        Rail().root.mainloop()


def check():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "todos.json")
        assert load(path)["todos"] == []

        naan, dal = {"text": "2x naan 🫓", "at": "18 DEC 14:05"}, {"text": "dal", "at": ""}
        state = {"todos": [naan], "trash": [dal], "x": 40, "folded": True}
        save(path, state)
        assert load(path) == state

        save(path, {"todos": [{**naan, "done": False}, {**dal, "done": True}], "x": 40, "folded": True})
        assert load(path) == state, "a file from before the bin existed"

        assert correct("Buy oat milk", "Buy soy milk") == [("kept", "Buy"), ("old", "oat"), ("new", "soy"), ("kept", "milk")]
        assert correct("Call home", "Call home today") == [("kept", "Call"), ("kept", "home"), ("new", "today")]
        assert all(max(tear_line(side)[5:24]) <= 17 for side in (True, False)), "a tear must miss the time stamp"
        assert blend("#000000", "#ff8000", 0.5) == "#804000"

        for broken in ("{not json", "[]", '{"todos": ["no fields"], "x": 1, "folded": false}'):
            path.write_text(broken, "utf-8")
            notice = load(path)["todos"][0]["text"]
            assert not path.exists()
            assert Path(folder, notice.split()[-1]).read_text("utf-8") == broken
    print("ok")


if __name__ == "__main__":
    check() if "--check" in sys.argv else main()
