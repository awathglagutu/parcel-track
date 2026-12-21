"""ParcelTrack launcher.

Double-click "Start ParcelTrack.bat" (Windows) or run `python launcher.py`.

What it does, in order:
  1. Uses this Python if it already has the packages in requirements.txt,
     otherwise creates a private .venv folder and installs them there.
  2. Creates a .env file with a random DJANGO_SECRET_KEY the first time (P4:
     the key is never written in source code; .env is ignored by Git).
  3. Applies database migrations.
  4. Anonymises recipient details 12 months after delivery (P3).
  5. Starts the server on http://127.0.0.1:8000 (or the next free port) and
     opens it in your browser.

Only the Python standard library is used here, so the launcher itself needs no
installation. Run `python launcher.py --cli` for a text-only version.
"""
import os
import queue
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
ENV_FILE = ROOT / ".env"
REQUIRED_MODULES = ("django", "axes", "argon2", "PIL")
IS_WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW: no console flashes

# Django's standard runserver chatter, not useful in the activity log
SERVER_NOISE = ("Quit the server with", "This is a development server", "Use a production WSGI",
                "production setting", "For more information on production", "howto/deployment",
                "Watching for file changes")

# Same palette as templates/partials/app.css
PAPER = "#EEF1F5"
SURFACE = "#FFFFFF"
INK = "#131C33"
INK_2 = "#4A5470"
INK_3 = "#737C93"
LINE = "#D8DDE6"
TAPE = "#FFC72C"
TAPE_DEEP = "#E5A800"
GO = "#1E7A5A"
STOP = "#B8321C"
STATUS_STYLES = {  # pill background, text colour (matches .pill-* classes)
    "stopped": ("#E6E9F0", "#3D465C", "Stopped"),
    "working": ("#FFF0C7", "#7A5200", "Starting…"),
    "running": ("#DCF0E6", "#16613F", "Running"),
    "error": ("#FADFD9", "#A12A16", "Needs attention"),
}


# ---------------------------------------------------------------------------
# Environment set-up (shared by the window and --cli mode)
# ---------------------------------------------------------------------------
def venv_python():
    return VENV / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def has_requirements(python):
    code = "import " + ", ".join(REQUIRED_MODULES)
    try:
        return subprocess.run([str(python), "-c", code], capture_output=True,
                              creationflags=NO_WINDOW, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def console_python():
    """pythonw.exe has no console output; use python.exe next to it for child processes."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return exe.parent / "python.exe"
    return exe


def child_env():
    env = os.environ.copy()
    env.update(read_env_file())
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def read_env_file():
    values = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    return values


def ensure_env_file(say):
    if "DJANGO_SECRET_KEY" in os.environ or "DJANGO_SECRET_KEY" in read_env_file():
        return
    key = secrets.token_urlsafe(50)
    with ENV_FILE.open("a", encoding="utf-8") as f:
        f.write("# Created by launcher.py. Keep this file private; it is ignored by Git.\n")
        f.write(f"DJANGO_SECRET_KEY={key}\n")
    say("Created .env with a new random secret key.")


def run_streamed(cmd, say, env=None):
    """Run a command, sending each output line to `say`. Returns the exit code."""
    proc = subprocess.Popen(
        [str(c) for c in cmd], cwd=ROOT, env=env or child_env(),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            say(line)
    return proc.wait()


def ensure_python(say):
    """Return a Python that has the project's packages, installing them if needed."""
    here = console_python()
    if has_requirements(here):
        say(f"Using Python {sys.version.split()[0]} (packages already installed).")
        return here
    py = venv_python()
    if not py.exists():
        say("First run: creating a private Python environment in .venv …")
        code = run_streamed([here, "-m", "venv", VENV], say)
        if code != 0:
            raise RuntimeError("Could not create the .venv folder.")
    if not has_requirements(py):
        say("Installing packages from requirements.txt (needs internet, about a minute) …")
        code = run_streamed([py, "-m", "pip", "install", "--disable-pip-version-check",
                             "-r", ROOT / "requirements.txt"], say)
        if code != 0:
            raise RuntimeError("Package installation failed. Check your internet connection.")
    say("Packages ready.")
    return py


def run_retention(python, say):
    """Policy P3: anonymise recipients 12 months after delivery. Runs at every start, so nobody has to
    remember it. A problem here is reported but never stops the app from starting."""
    if run_streamed([python, "manage.py", "anonymise_old_parcels"], say) != 0:
        say("The 12-month personal data clean-up did not finish. See the messages above.")


def free_port(start=8000):
    for port in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("No free port between 8000 and 8019.")


def wait_until_up(url, proc, timeout=40):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        try:
            urllib.request.urlopen(url + "track/", timeout=2)
            return True
        except Exception:
            time.sleep(0.5)
    return False


def open_folder(path):
    if IS_WINDOWS:
        os.startfile(path)  # noqa: S606 - opens Explorer on the project folder
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


# ---------------------------------------------------------------------------
# Text-only mode
# ---------------------------------------------------------------------------
def run_cli():
    say = print
    print("ParcelTrack launcher\n")
    try:
        py = ensure_python(say)
        ensure_env_file(say)
        say("Applying database migrations …")
        if run_streamed([py, "manage.py", "migrate", "--noinput"], say) != 0:
            raise RuntimeError("Migrations failed.")
        run_retention(py, say)
        port = free_port()
        url = f"http://127.0.0.1:{port}/"
        say(f"\nParcelTrack is starting at {url}  (press Ctrl+C to stop)\n")
        threading.Timer(3, lambda: webbrowser.open(url)).start()
        subprocess.call([str(py), "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"],
                        cwd=ROOT, env=child_env())
    except KeyboardInterrupt:
        pass
    except RuntimeError as exc:
        print(f"\nProblem: {exc}")
        input("Press Enter to close.")


# ---------------------------------------------------------------------------
# Window
# ---------------------------------------------------------------------------
def run_gui():
    import tkinter as tk
    from tkinter import font as tkfont

    class FlatButton(tk.Label):
        """A coloured button that looks the same on Windows, macOS and Linux."""

        def __init__(self, master, text, command, bg, fg, hover, border=None, **kw):
            super().__init__(master, text=text, bg=bg, fg=fg, cursor="hand2",
                             padx=18, pady=10, font=kw.pop("font"), takefocus=1,
                             highlightthickness=1 if border else 0,
                             highlightbackground=border or bg, highlightcolor=INK, **kw)
            self.colors = (bg, fg, hover)
            self.command = command
            self.enabled = True
            self.bind("<Enter>", lambda e: self.enabled and self.config(bg=hover))
            self.bind("<Leave>", lambda e: self.config(bg=self.colors[0]))
            self.bind("<Button-1>", lambda e: self.invoke())
            self.bind("<Return>", lambda e: self.invoke())
            self.bind("<space>", lambda e: self.invoke())

        def invoke(self):
            if self.enabled:
                self.command()

        def set_enabled(self, on):
            self.enabled = on
            bg, fg, _ = self.colors
            self.config(bg=bg, fg=fg if on else "#A4ABBD", cursor="hand2" if on else "arrow")

    class Launcher(tk.Tk):
        def __init__(self):
            super().__init__()
            self.title("ParcelTrack Launcher")
            self.configure(bg=PAPER)
            self.geometry("720x600")
            self.minsize(600, 520)
            self.events = queue.Queue()
            self.server = None
            self.python = None
            self.url = None
            self.busy = False

            family = self.pick_font(("Segoe UI", "Archivo", "Inter", "Helvetica Neue", "DejaVu Sans"))
            mono = self.pick_font(("Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono"))
            self.f_brand = (family, 17, "bold")
            self.f_by = (family, 9)
            self.f_h = (family, 15, "bold")
            self.f_body = (family, 10)
            self.f_btn = (family, 10, "bold")
            self.f_small = (family, 9)
            self.f_log = (mono, 9)

            self.build()
            self.set_status("stopped")
            self.after(100, self.drain_events)
            self.protocol("WM_DELETE_WINDOW", self.on_close)
            self.log("Ready. Select Start ParcelTrack to set up and run the app.")

        def pick_font(self, names):
            available = set(tkfont.families(self))
            return next((n for n in names if n in available), "TkDefaultFont")

        # ----- layout ---------------------------------------------------------
        def build(self):
            tape = tk.Canvas(self, height=6, bg=TAPE, highlightthickness=0)
            tape.pack(fill="x")
            tape.bind("<Configure>", lambda e: self.draw_tape(tape, e.width))

            header = tk.Frame(self, bg=INK, height=64)
            header.pack(fill="x")
            logo = tk.Canvas(header, width=34, height=34, bg=INK, highlightthickness=0)
            logo.pack(side="left", padx=(20, 10), pady=14)
            s = 34 / 32
            pts = [16, 2, 29, 8.5, 29, 23.5, 16, 30, 3, 23.5, 3, 8.5]
            logo.create_polygon([p * s for p in pts], fill=TAPE, outline="")
            logo.create_line([3 * s, 8.5 * s, 16 * s, 15 * s, 29 * s, 8.5 * s], fill=INK, width=2)
            logo.create_line([16 * s, 15 * s, 16 * s, 30 * s], fill=INK, width=2)
            logo.create_line([9.5 * s, 5.2 * s, 22.5 * s, 11.7 * s, 22.5 * s, 16.7 * s], fill=INK, width=2)
            names = tk.Frame(header, bg=INK)
            names.pack(side="left")
            tk.Label(names, text="ParcelTrack", font=self.f_brand, fg="white", bg=INK).pack(anchor="w")
            tk.Label(names, text="Launcher · KirimCepat", font=self.f_by, fg="#AEB6CB", bg=INK).pack(anchor="w")

            body = tk.Frame(self, bg=PAPER)
            body.pack(fill="both", expand=True, padx=20, pady=18)

            # Status panel
            card = tk.Frame(body, bg=SURFACE, highlightthickness=1, highlightbackground=LINE)
            card.pack(fill="x")
            inner = tk.Frame(card, bg=SURFACE)
            inner.pack(fill="x", padx=18, pady=16)
            top = tk.Frame(inner, bg=SURFACE)
            top.pack(fill="x")
            tk.Label(top, text="Local server", font=self.f_h, fg=INK, bg=SURFACE).pack(side="left")
            self.pill = tk.Label(top, font=self.f_small + ("bold",), padx=10, pady=2)
            self.pill.pack(side="left", padx=12)
            self.address = tk.Label(inner, text="Not running", font=self.f_body, fg=INK_3,
                                    bg=SURFACE, cursor="arrow")
            self.address.pack(anchor="w", pady=(6, 12))
            self.address.bind("<Button-1>", lambda e: self.open_browser())

            row = tk.Frame(inner, bg=SURFACE)
            row.pack(fill="x")
            self.btn_start = FlatButton(row, "Start ParcelTrack", self.start, TAPE, INK, "#FFD45A",
                                        border=TAPE_DEEP, font=self.f_btn)
            self.btn_start.pack(side="left")
            self.btn_open = FlatButton(row, "Open in browser", self.open_browser, INK, "white", "#24304F",
                                       font=self.f_btn)
            self.btn_open.pack(side="left", padx=8)
            self.btn_stop = FlatButton(row, "Stop", self.stop, SURFACE, STOP, "#FDF1EE",
                                       border="#E7B7AE", font=self.f_btn)
            self.btn_stop.pack(side="left")

            # Secondary tools
            tools = tk.Frame(body, bg=PAPER)
            tools.pack(fill="x", pady=(14, 0))
            self.btn_admin = FlatButton(tools, "Create admin account", self.create_admin_dialog,
                                        PAPER, INK, "#E2E6EE", border=LINE, font=self.f_small)
            self.btn_admin.pack(side="left")
            self.btn_tests = FlatButton(tools, "Run security tests", self.run_tests,
                                        PAPER, INK, "#E2E6EE", border=LINE, font=self.f_small)
            self.btn_tests.pack(side="left", padx=8)
            FlatButton(tools, "Open project folder", lambda: open_folder(ROOT),
                       PAPER, INK, "#E2E6EE", border=LINE, font=self.f_small).pack(side="left")

            # Activity log
            tk.Label(body, text="Activity", font=self.f_btn, fg=INK_2, bg=PAPER).pack(anchor="w", pady=(18, 6))
            logframe = tk.Frame(body, bg=SURFACE, highlightthickness=1, highlightbackground=LINE)
            logframe.pack(fill="both", expand=True)
            self.text = tk.Text(logframe, font=self.f_log, bg=SURFACE, fg=INK_2, relief="flat",
                                wrap="word", padx=12, pady=10, height=10, state="disabled",
                                highlightthickness=0, borderwidth=0)
            scroll = tk.Scrollbar(logframe, command=self.text.yview)
            self.text.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            self.text.pack(side="left", fill="both", expand=True)
            self.text.tag_configure("ok", foreground=GO)
            self.text.tag_configure("bad", foreground=STOP)
            self.text.tag_configure("time", foreground="#A4ABBD")

            tk.Label(body, text="Closing this window stops the server.", font=self.f_small,
                     fg=INK_3, bg=PAPER).pack(anchor="w", pady=(8, 0))

        def draw_tape(self, canvas, width):
            canvas.delete("all")
            for x in range(-10, width + 10, 16):
                canvas.create_line(x, 6, x + 6, 0, fill=TAPE_DEEP, width=2)

        # ----- state ----------------------------------------------------------
        def set_status(self, state):
            bg, fg, label = STATUS_STYLES[state]
            self.pill.config(text="● " + label, bg=bg, fg=fg)
            running = state == "running"
            working = state == "working" or self.busy
            self.btn_start.set_enabled(not running and not working)
            self.btn_stop.set_enabled(running)
            self.btn_open.set_enabled(running)
            self.btn_admin.set_enabled(not working)
            self.btn_tests.set_enabled(not working)
            if running:
                self.address.config(text=f"{self.url}   (select to open)", fg="#2F55A4", cursor="hand2",
                                    font=self.f_body + ("underline",))
            else:
                self.address.config(text="Not running", fg=INK_3, cursor="arrow", font=self.f_body)

        def log(self, line, tag=None):
            self.text.configure(state="normal")
            self.text.insert("end", time.strftime("%H:%M:%S  "), "time")
            self.text.insert("end", line + "\n", tag)
            self.text.see("end")
            self.text.configure(state="disabled")

        def post(self, kind, value=None, tag=None):
            self.events.put((kind, value, tag))

        def drain_events(self):
            try:
                while True:
                    kind, value, tag = self.events.get_nowait()
                    if kind == "log":
                        self.log(value, tag)
                    elif kind == "status":
                        self.set_status(value)
                    elif kind == "open":
                        self.open_browser()
            except queue.Empty:
                pass
            self.after(100, self.drain_events)

        def say(self, line):
            low = line.lower()
            tag = "bad" if ("error" in low or "traceback" in low or "failed" in low) else None
            self.post("log", line, tag)

        def background(self, work):
            threading.Thread(target=work, daemon=True).start()

        def prepare(self):
            if self.python is None:
                self.python = ensure_python(self.say)
            ensure_env_file(self.say)
            self.say("Applying database migrations …")
            if run_streamed([self.python, "manage.py", "migrate", "--noinput"], self.say) != 0:
                raise RuntimeError("Database migrations failed. See the messages above.")
            run_retention(self.python, self.say)

        # ----- actions --------------------------------------------------------
        def start(self):
            self.set_status("working")

            def work():
                try:
                    self.prepare()
                    port = free_port()
                    self.url = f"http://127.0.0.1:{port}/"
                    self.say(f"Starting server on {self.url} …")
                    self.server = subprocess.Popen(
                        [str(self.python), "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"],
                        cwd=ROOT, env=child_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
                    )
                    threading.Thread(target=self.pump_server, args=(self.server,), daemon=True).start()
                    if not wait_until_up(self.url, self.server):
                        raise RuntimeError("The server did not start. See the messages above.")
                    self.post("log", f"ParcelTrack is running at {self.url}", "ok")
                    self.post("status", "running")
                    self.post("open")
                except RuntimeError as exc:
                    self.post("log", str(exc), "bad")
                    self.stop_server()
                    self.post("status", "error")
                except Exception as exc:  # unexpected: keep the window usable
                    self.post("log", f"Unexpected problem: {exc}", "bad")
                    self.stop_server()
                    self.post("status", "error")

            self.background(work)

        def pump_server(self, proc):
            for line in proc.stdout:
                line = line.rstrip()
                if line and not any(noise in line for noise in SERVER_NOISE):
                    self.say(line)
            if self.server is proc:  # stopped on its own
                self.server = None
                self.post("log", "Server stopped.")
                self.post("status", "stopped")

        def stop_server(self):
            proc, self.server = self.server, None
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

        def stop(self):
            self.stop_server()
            self.log("Server stopped.")
            self.set_status("stopped")

        def open_browser(self):
            if self.server and self.url:
                webbrowser.open(self.url)

        def run_tests(self):
            self.busy = True
            previous = "running" if self.server else "stopped"
            self.set_status(previous)

            def work():
                try:
                    if self.python is None:
                        self.python = ensure_python(self.say)
                    ensure_env_file(self.say)
                    self.say("Running the security test suite (about 30 seconds) …")
                    code = run_streamed([self.python, "manage.py", "test", "-v", "1"],
                                        lambda l: None if "AXES:" in l or "AxesProxyHandler" in l or set(l) <= {".", "E", "F"} else self.say(l))
                    if code == 0:
                        self.post("log", "All tests passed.", "ok")
                    else:
                        self.post("log", "Some tests failed. See the messages above.", "bad")
                except RuntimeError as exc:
                    self.post("log", str(exc), "bad")
                finally:
                    self.busy = False
                    self.post("status", "running" if self.server else "stopped")

            self.background(work)

        def create_admin_dialog(self):
            dlg = tk.Toplevel(self)
            dlg.title("Create admin account")
            dlg.configure(bg=SURFACE)
            dlg.resizable(False, False)
            dlg.transient(self)
            dlg.grab_set()
            tk.Frame(dlg, bg=TAPE, height=4).pack(fill="x")
            box = tk.Frame(dlg, bg=SURFACE)
            box.pack(padx=22, pady=18)
            tk.Label(box, text="Create admin account", font=self.f_h, fg=INK, bg=SURFACE).pack(anchor="w")
            tk.Label(box, text="Admins manage accounts and assign parcels to riders.\n"
                               "Use a password of at least 10 characters.",
                     font=self.f_small, fg=INK_3, bg=SURFACE, justify="left").pack(anchor="w", pady=(2, 12))
            entries = {}
            for key, label, show in (("user", "Username", ""), ("email", "Email (optional)", ""),
                                     ("pw1", "Password", "•"), ("pw2", "Confirm password", "•")):
                tk.Label(box, text=label, font=self.f_btn, fg=INK, bg=SURFACE).pack(anchor="w")
                e = tk.Entry(box, font=self.f_body, show=show, width=34, relief="flat",
                             highlightthickness=1, highlightbackground="#C3CAD7", highlightcolor="#2F55A4")
                e.pack(anchor="w", ipady=6, pady=(3, 10))
                entries[key] = e
            msg = tk.Label(box, text="", font=self.f_small, fg=STOP, bg=SURFACE, wraplength=300, justify="left")
            msg.pack(anchor="w")
            entries["user"].focus_set()

            def submit():
                user = entries["user"].get().strip()
                pw1, pw2 = entries["pw1"].get(), entries["pw2"].get()
                if not user or not pw1:
                    msg.config(text="Enter a username and password.")
                    return
                if pw1 != pw2:
                    msg.config(text="The two passwords don't match.")
                    return
                msg.config(text="Creating account …", fg=INK_3)
                save.set_enabled(False)

                def work():
                    try:
                        if self.python is None:
                            self.python = ensure_python(self.say)
                        ensure_env_file(self.say)
                        run_streamed([self.python, "manage.py", "migrate", "--noinput"], lambda l: None)
                        env = child_env()
                        env.update(PT_ADMIN_USERNAME=user, PT_ADMIN_PASSWORD=pw1,
                                   PT_ADMIN_EMAIL=entries["email"].get().strip())
                        res = subprocess.run([str(self.python), "manage.py", "create_admin"], cwd=ROOT, env=env,
                                             capture_output=True, text=True, encoding="utf-8",
                                             errors="replace", creationflags=NO_WINDOW)
                        out = (res.stdout + res.stderr).strip().splitlines()
                        text = out[-1].replace("CommandError: ", "") if out else "Unknown error."
                    except RuntimeError as exc:
                        res, text = None, str(exc)

                    def finish():
                        if res is not None and res.returncode == 0:
                            self.log(text, "ok")
                            dlg.destroy()
                        else:
                            msg.config(text=text, fg=STOP)
                            save.set_enabled(True)
                    self.after(0, finish)

                self.background(work)

            buttons = tk.Frame(box, bg=SURFACE)
            buttons.pack(fill="x", pady=(10, 0))
            save = FlatButton(buttons, "Create account", submit, INK, "white", "#24304F", font=self.f_btn)
            save.pack(side="left")
            FlatButton(buttons, "Cancel", dlg.destroy, SURFACE, INK, PAPER, border=LINE,
                       font=self.f_btn).pack(side="left", padx=8)
            dlg.update_idletasks()
            x = self.winfo_rootx() + (self.winfo_width() - dlg.winfo_reqwidth()) // 2
            y = self.winfo_rooty() + max(20, (self.winfo_height() - dlg.winfo_reqheight()) // 2)
            dlg.geometry(f"+{x}+{y}")
            dlg.bind("<Return>", lambda e: submit())
            dlg.bind("<Escape>", lambda e: dlg.destroy())

        def on_close(self):
            self.stop_server()
            self.destroy()

    Launcher().mainloop()


def main():
    os.chdir(ROOT)
    if "--cli" in sys.argv:
        return run_cli()
    try:
        import tkinter  # noqa: F401
    except ImportError:
        # No window toolkit: fall back to text mode in a visible console.
        if Path(sys.executable).name.lower() == "pythonw.exe":
            subprocess.Popen([str(console_python()), str(Path(__file__)), "--cli"],
                             creationflags=0x00000010)  # CREATE_NEW_CONSOLE
            return
        return run_cli()
    run_gui()


if __name__ == "__main__":
    main()
