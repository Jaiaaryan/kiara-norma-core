"""Device under test: the program that runs on the Raspberry Pi Zero W (v1.1) with the Automation HAT.

Sim mode: the program is NOT executed. A small AST interpreter (whitelist, virtual time) turns it into a
per-channel switching schedule; the electrical model reads the level at sim time from that schedule.
Real mode: the file is copied to the Pi over ssh (bench yaml `dut.ssh`) or handed to the operator.

Supported python: imports of `time` / `automationhat`, numbers / bools / strings, arithmetic, comparisons,
assignments, if / while / for-range, break / continue / pass, simple functions, print (ignored),
`time.sleep`, `time.time`, `automationhat.relay.<one|two|three>.on/off/toggle/write/read/is_on/is_off`,
`automationhat.output.<...>` (same methods), `automationhat.light.*` (ignored).
"""
from __future__ import annotations

import ast
import operator
import subprocess
import tempfile
from pathlib import Path

DUT_DIR = Path(__file__).resolve().parents[1] / "dut"
CHANNELS = [f"{g}.{n}" for g in ("relay", "output") for n in ("one", "two", "three")]
HORIZON_S = 300.0       # virtual seconds that get interpreted; periodic programs are extended from their last cycle
MAX_STEPS = 1_000_000


class DutError(Exception):
    pass


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Stop(Exception):
    """Horizon reached (program still running)."""


_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow}
_CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt,
        ast.GtE: operator.ge, ast.Is: operator.is_, ast.IsNot: operator.is_not}
_SAFE_FUNCS = {"range": range, "int": int, "float": float, "abs": abs, "min": min, "max": max, "round": round,
               "bool": bool, "len": len, "str": str, "list": list, "enumerate": lambda x: list(enumerate(x)), "zip": lambda *a: list(zip(*a)), "sum": sum}


class _Interp:
    def __init__(self):
        self.t = 0.0
        self.steps = 0
        self.level = {c: False for c in CHANNELS}
        self.events: dict[str, list[tuple[float, bool]]] = {c: [] for c in CHANNELS}
        self.globals: dict = {}
        self.modules: dict[str, str] = {}     # local name -> module ("time" / "automationhat")
        self.funcs: dict[str, ast.FunctionDef] = {}
        self.aliases: dict[str, str] = {}     # from-imports: local name -> dotted path
        self.last_io_t = -1.0
        self.io_same_t = 0

    # ---- statements
    def run(self, tree: ast.Module):
        try:
            self.block(tree.body, self.globals)
        except _Stop:
            return True      # still running at the horizon
        except _Return:
            pass
        return False

    def tick(self):
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise DutError("program does too much without time.sleep (busy loop?)")

    def block(self, body, env):
        for st in body:
            self.stmt(st, env)

    def stmt(self, st, env):
        self.tick()
        if isinstance(st, ast.Import):
            for a in st.names:
                if a.name not in ("time", "automationhat"):
                    raise DutError(f"line {st.lineno}: import {a.name} is not supported on the twin")
                self.modules[a.asname or a.name] = a.name
        elif isinstance(st, ast.ImportFrom):
            if st.module not in ("time", "automationhat"):
                raise DutError(f"line {st.lineno}: import from {st.module} is not supported on the twin")
            for a in st.names:
                self.aliases[a.asname or a.name] = f"{st.module}.{a.name}"
        elif isinstance(st, ast.Assign):
            v = self.expr(st.value, env)
            for tg in st.targets:
                self.assign(tg, v, env)
        elif isinstance(st, ast.AnnAssign):
            if st.value is not None:
                self.assign(st.target, self.expr(st.value, env), env)
        elif isinstance(st, ast.AugAssign):
            cur = self.expr(ast.Name(id=st.target.id, ctx=ast.Load()), env) if isinstance(st.target, ast.Name) else None
            if cur is None or type(st.op) not in _BIN:
                raise DutError(f"line {st.lineno}: unsupported augmented assignment")
            self.assign(st.target, _BIN[type(st.op)](cur, self.expr(st.value, env)), env)
        elif isinstance(st, ast.Expr):
            self.expr(st.value, env)
        elif isinstance(st, ast.If):
            self.block(st.body if self.expr(st.test, env) else st.orelse, env)
        elif isinstance(st, ast.While):
            while self.expr(st.test, env):
                self.tick()
                try:
                    self.block(st.body, env)
                except _Break:
                    break
                except _Continue:
                    continue
        elif isinstance(st, ast.For):
            it = self.expr(st.iter, env)
            if isinstance(it, dict):
                it = list(it)
            if not isinstance(it, (range, list, tuple, str)):
                raise DutError(f"line {st.lineno}: for loops only over range(), a list or a string")
            for v in it:
                self.tick()
                self.assign(st.target, v, env)
                try:
                    self.block(st.body, env)
                except _Break:
                    break
                except _Continue:
                    continue
        elif isinstance(st, ast.FunctionDef):
            self.funcs[st.name] = st
        elif isinstance(st, ast.Return):
            raise _Return(self.expr(st.value, env) if st.value is not None else None)
        elif isinstance(st, ast.Break):
            raise _Break()
        elif isinstance(st, ast.Continue):
            raise _Continue()
        elif isinstance(st, ast.Pass):
            pass
        elif isinstance(st, ast.Try):            # try: ... except KeyboardInterrupt: cleanup
            self.block(st.body, env)
            self.block(st.finalbody, env)
        elif isinstance(st, ast.Global):
            pass
        else:
            raise DutError(f"line {st.lineno}: {type(st).__name__} is not supported on the twin")

    def assign(self, target, value, env):
        if isinstance(target, ast.Name):
            (env if target.id in env or env is self.globals else env)[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            for tg, v in zip(target.elts, value):
                self.assign(tg, v, env)
        else:
            raise DutError(f"line {target.lineno}: unsupported assignment target")

    # ---- expressions
    def dotted(self, node) -> str | None:
        parts = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None
        if node.id in self.modules:
            return ".".join([self.modules[node.id], *reversed(parts)])
        if node.id in self.aliases:
            return ".".join([self.aliases[node.id], *reversed(parts)])
        return None

    def expr(self, e, env):
        if isinstance(e, ast.Constant):
            return e.value
        if isinstance(e, ast.Name):
            if e.id in env:
                return env[e.id]
            if e.id in self.globals:
                return self.globals[e.id]
            if e.id == "__name__":
                return "__main__"
            if e.id in ("True", "False", "None"):
                return {"True": True, "False": False, "None": None}[e.id]
            raise DutError(f"line {e.lineno}: unknown name '{e.id}'")
        if isinstance(e, ast.BinOp) and type(e.op) in _BIN:
            return _BIN[type(e.op)](self.expr(e.left, env), self.expr(e.right, env))
        if isinstance(e, ast.UnaryOp):
            v = self.expr(e.operand, env)
            return (not v) if isinstance(e.op, ast.Not) else (-v if isinstance(e.op, ast.USub) else +v)
        if isinstance(e, ast.BoolOp):
            vals = [self.expr(v, env) for v in e.values]
            return all(vals) if isinstance(e.op, ast.And) else any(vals)
        if isinstance(e, ast.Compare):
            left = self.expr(e.left, env)
            for op, right in zip(e.ops, e.comparators):
                r = self.expr(right, env)
                if type(op) not in _CMP or not _CMP[type(op)](left, r):
                    return False
                left = r
            return True
        if isinstance(e, ast.IfExp):
            return self.expr(e.body if self.expr(e.test, env) else e.orelse, env)
        if isinstance(e, (ast.Tuple, ast.List)):
            return [self.expr(v, env) for v in e.elts]
        if isinstance(e, ast.Dict):
            return {self.expr(k, env): self.expr(v, env) for k, v in zip(e.keys, e.values)}
        if isinstance(e, ast.Subscript):
            base = self.expr(e.value, env)
            if isinstance(e.slice, ast.Slice):
                sl = e.slice
                return base[slice(*(self.expr(x, env) if x is not None else None for x in (sl.lower, sl.upper, sl.step)))]
            return base[self.expr(e.slice, env)]
        if isinstance(e, ast.Attribute) and self.dotted(e) is None:
            raise DutError(f"line {e.lineno}: attribute .{e.attr} is not supported on the twin")
        if isinstance(e, ast.JoinedStr):
            return ""
        if isinstance(e, ast.Call):
            return self.call(e, env)
        raise DutError(f"line {getattr(e, 'lineno', '?')}: {type(e).__name__} is not supported on the twin")

    def call(self, e: ast.Call, env):
        args = [self.expr(a, env) for a in e.args]
        path = self.dotted(e.func)
        if path is None and isinstance(e.func, ast.Name):
            name = e.func.id
            if name == "print":
                return None
            if name in self.funcs:
                fn = self.funcs[name]
                local = {a.arg: v for a, v in zip(fn.args.args, args)}
                for a, d in zip(reversed(fn.args.args), reversed(fn.args.defaults)):
                    local.setdefault(a.arg, self.expr(d, env))
                for kw in e.keywords:
                    local[kw.arg] = self.expr(kw.value, env)
                try:
                    self.block(fn.body, local)
                except _Return as r:
                    return r.value
                return None
            if name in _SAFE_FUNCS:
                return _SAFE_FUNCS[name](*args)
            raise DutError(f"line {e.lineno}: call to '{name}' is not supported on the twin")
        if path is None and isinstance(e.func, ast.Attribute):
            obj = self.expr(e.func.value, env)
            if isinstance(obj, str) and e.func.attr in ("upper", "lower", "strip", "split", "replace"):
                return getattr(obj, e.func.attr)(*args)
            if isinstance(obj, dict) and e.func.attr in ("get", "keys", "values", "items"):
                r = getattr(obj, e.func.attr)(*args)
                return r if e.func.attr == "get" else list(r)
        if path is None:
            raise DutError(f"line {e.lineno}: unsupported call")
        if path == "time.sleep":
            dt = float(args[0]) if args else 0.0
            if dt < 0:
                raise DutError(f"line {e.lineno}: time.sleep with a negative value")
            self.t += dt
            if self.t >= HORIZON_S:
                raise _Stop()
            return None
        if path in ("time.time", "time.monotonic", "time.perf_counter"):
            return self.t
        if path.startswith("automationhat."):
            return self.hat(path.split(".")[1:], args, e.lineno)
        raise DutError(f"line {e.lineno}: {path}() is not supported on the twin")

    def hat(self, parts: list[str], args, lineno):
        if parts[0] in ("light", "enable_auto_lights", "setup") or parts == ["is_automation_hat"]:
            return True
        if len(parts) == 3 and f"{parts[0]}.{parts[1]}" in self.level:
            ch, m = f"{parts[0]}.{parts[1]}", parts[2]
            cur = self.level[ch]
            if m in ("read", "is_on"):
                return cur
            if m == "is_off":
                return not cur
            new = {"on": True, "off": False, "toggle": not cur}.get(m)
            if m == "write":
                new = bool(args[0]) if args else False
            if new is None:
                raise DutError(f"line {lineno}: automationhat.{ch}.{m}() does not exist")
            # a relay can not follow kHz toggling: catch loops without a sleep early
            self.io_same_t = self.io_same_t + 1 if self.t == self.last_io_t else 0
            self.last_io_t = self.t
            if self.io_same_t > 200:
                raise DutError("program switches outputs in a loop without time.sleep")
            if new != cur:
                self.level[ch] = new
                self.events[ch].append((self.t, new))
            return None
        if parts[0] in ("input", "analog"):
            return 0
        raise DutError(f"line {lineno}: automationhat.{'.'.join(parts)} is not supported on the twin")


class Program:
    """Interpreted program: switching schedule per channel (virtual time, t = 0 at program start)."""

    def __init__(self, code: str):
        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            raise DutError(f"syntax error in line {e.lineno}: {e.msg}") from e
        it = _Interp()
        try:
            self.looping = it.run(tree)
        except DutError:
            raise
        except (_Break, _Continue):
            raise DutError("break / continue outside a loop") from None
        except RecursionError:
            raise DutError("recursion too deep") from None
        except Exception as e:  # noqa: BLE001 - whatever the program does wrong ends up as a deploy error
            raise DutError(f"{type(e).__name__}: {e}") from e
        self.end_t = it.t
        self.events = it.events
        self.cycle: dict[str, tuple[float, float, int] | None] = {}   # channel -> (cycle start, period, toggles per cycle)
        for ch, ev in self.events.items():
            self.cycle[ch] = _find_cycle([t for t, _ in ev][-2000:]) if self.looping else None

    def level(self, ch: str, t: float) -> bool:
        ev = self.events.get(ch) or []
        cyc = self.cycle.get(ch)
        if cyc and t >= cyc[0] + cyc[1]:
            t = cyc[0] + (t - cyc[0]) % cyc[1]
        lv = False
        for te, l in ev:
            if te > t:
                break
            lv = l
        return lv

    def summary(self, ch: str) -> dict:
        """Steady-state numbers of a channel (what an ideal instrument would measure)."""
        ev = self.events.get(ch) or []
        cyc = self.cycle.get(ch)
        if not cyc:
            return {"static": bool(ev[-1][1]) if ev else False, "changes": len(ev)}
        t0, period, _ = cyc
        inside = [(t, l) for t, l in ev if t0 - 1e-9 <= t < t0 + period - 1e-9]
        on = 0.0
        for i, (t, l) in enumerate(inside):
            t1 = inside[i + 1][0] if i + 1 < len(inside) else t0 + period
            if l:
                on += t1 - t
        n = len(inside)
        rise = next((t for t, l in inside if l), t0)
        # one cycle as [level, seconds] (any pattern: morse, bursts, ...); the bench matches the measured trace against it
        dwells = [[bool(l), round((inside[i + 1][0] if i + 1 < n else t0 + period) - t, 4)] for i, (t, l) in enumerate(inside)]
        simple = n == 2 or (len({d for _, d in dwells}) == 1)
        return {"toggle_interval_s": round(period / n, 4), "period_s": round(period, 4), "frequency_hz": round(1 / period, 5),
                "duty": round(on / period, 4), "t_rise": round(rise, 4), "simple": n == 2, "regular": simple,
                "changes": len(ev), "dwells": dwells}

    def analysis(self) -> dict:
        out: dict = {"relay": {}, "output": {}, "error": None}
        for ch in CHANNELS:
            g, n = ch.split(".")
            out[g][n] = self.summary(ch)
        return out


def _find_cycle(times: list[float]) -> tuple[float, float, int] | None:
    """Smallest repeating pattern at the end of a list of toggle times -> (start of the last full cycle, period, toggles)."""
    d = [b - a for a, b in zip(times, times[1:])]
    n = len(d)
    for k in range(2, n // 2 + 1, 2):
        reps = min(n // k, 3)
        if reps >= 2 and all(abs(d[-1 - j] - d[-1 - j - k * r]) < 1e-6 for j in range(k) for r in range(1, reps)):
            return times[-1 - k], sum(d[-k:]), k
    return None


class Dut:
    """The board's program + where it runs. One instance per Simulator; `board_dut` = dut block of the board json."""

    def __init__(self):
        self.info: dict | None = None
        self.original = ""
        self.code = ""
        self.name = ""
        self.version = 0
        self.program: Program | None = None
        self.t0 = 0.0
        self.deployed: str | None = None
        self.error: str | None = None

    def load(self, board_dut: dict | None, sim_time: float):
        """Board (re)loaded: power-on with the program that is on the board (first time: the original)."""
        prev = self.info["name"] if self.info else None
        self.info = board_dut
        if board_dut is None:
            self.program, self.code, self.name, self.version, self.deployed = None, "", "", 0, None
            return
        if prev != board_dut["name"] or not self.code:
            self.original = (DUT_DIR / board_dut["firmware"]).read_text()
            self.code, self.name, self.version = self.original, board_dut["name"], 1
        self._interpret(sim_time)
        self.deployed = "sim"

    def _interpret(self, sim_time: float):
        self.program = Program(self.code)
        self.t0 = sim_time
        self.error = None

    # ---- electrical side
    def level(self, ch: str, sim_time: float) -> bool:
        return bool(self.program and self.program.level(ch, max(0.0, sim_time - self.t0)))

    def signal(self, net: dict, sim_time: float) -> dict:
        """Net of type dut -> the equivalent classic signal right now (pwm with phase, or the present dc level)."""
        hi, lo = net.get("high", 5.0), net.get("low", 0.0)
        ch = net["channel"]
        nz = net.get("noise", 0.004)
        s = self.program.summary(ch) if self.program else {}
        if s.get("simple"):
            return {"type": "pwm", "freq": 1 / s["period_s"], "duty": s["duty"], "high": hi, "low": lo,
                    "t0": self.t0 + s["t_rise"], "noise": nz, "dut": ch}
        return {"type": "dc", "v": hi if self.level(ch, sim_time) else lo, "noise": nz, "dut": ch}

    def state(self, sim_time: float) -> dict:
        return {"version": self.version, "name": self.name, "running": self.program is not None,
                "relay": {n: self.level(f"relay.{n}", sim_time) for n in ("one", "two", "three")}}

    def describe(self) -> dict:
        i = self.info or {}
        return {"name": self.name, "version": self.version, "language": i.get("language", "python"), "code": self.code,
                "original": self.original, "target": i.get("target"), "spec": i.get("spec"), "doc": i.get("doc"),
                "setup": i.get("setup", []), "deployed": self.deployed,
                "analysis": self.program.analysis() if self.program else {"relay": {}, "output": {}, "error": self.error}}

    # ---- deploy
    def deploy(self, code: str, name: str | None, sim_time: float, mode: str, ssh: dict | None, operator_confirmed: bool = False) -> dict:
        if self.info is None:
            return {"ok": False, "error": "this board has no program (no dut block in the board json)"}
        try:
            prog = Program(code)      # also the syntax / sanity check for real mode
        except DutError as e:
            return {"ok": False, "error": str(e), "version": self.version, "deployed": self.deployed,
                    "needs_operator": False, "operator_text": "", "analysis": None}
        res = {"needs_operator": False, "operator_text": "", "error": None}
        how = "sim"
        if mode == "real":
            if ssh and ssh.get("host"):
                try:
                    _ssh_deploy(code, name or self.name, ssh)
                    how = "ssh"
                except (OSError, subprocess.SubprocessError) as e:
                    return {"ok": False, "error": f"ssh deploy failed: {e}", "version": self.version, "deployed": self.deployed,
                            "needs_operator": False, "operator_text": "", "analysis": None}
            else:
                how = "operator"
                if not operator_confirmed:
                    return {
                        "ok": False,
                        "needs_operator": True,
                        "operator_text": (
                            f"Copy {name or self.name} to the Raspberry Pi and restart the relay program. "
                            "Confirm when the new program is running."
                        ),
                    }
        self.code, self.name = code, name or self.name
        self.version += 1
        self.program, self.t0, self.error, self.deployed = prog, sim_time, None, how
        return {"ok": True, "version": self.version, "deployed": how, **res, "analysis": prog.analysis()}

    def reset(self, sim_time: float, mode: str, ssh: dict | None, operator_confirmed: bool = False) -> dict:
        if self.info is None:
            return {"ok": False, "error": "this board has no program"}
        res = self.deploy(self.original, self.info["name"], sim_time, mode, ssh, operator_confirmed)
        if res.get("ok"):
            self.version = res["version"] = 1
        return res


def check(code: str) -> dict:
    """Vibe skill "check_program": interpret without running. ok + per-channel analysis, or the reason it is rejected."""
    try:
        return {"ok": True, "error": None, "analysis": Program(code).analysis()}
    except DutError as e:
        return {"ok": False, "error": str(e), "analysis": None}


def read_pi_source(name: str, ssh: dict) -> str:
    dest, path, port, opts, pre = _pi_connection(name, ssh)
    with tempfile.TemporaryDirectory() as directory:
        local = Path(directory) / "running.py"
        subprocess.run([*pre, "scp", "-P", port, *opts, f"{dest}:{path}", str(local)], check=True,
                       timeout=20, capture_output=True)
        return local.read_text()


def _ssh_deploy(code: str, name: str, ssh: dict):
    """Vibe skill "deploy_pi": scp the file to the Pi, install it and restart the program.
    ssh: {host, user?, port?, password_file?, path?, service?, restart?}. With `service` the file is installed with sudo
    at `path` and the systemd unit is restarted + checked; otherwise `restart` is run as a shell command."""
    dest, path, port, opts, pre = _pi_connection(name, ssh)
    service, restart = ssh.get("service"), ssh.get("restart")
    if not service and not restart:
        raise OSError("configure dut.ssh.service (systemd unit) or dut.ssh.restart to restart the program on the Pi")
    tmp_remote = f"/tmp/vibe_{Path(name).name}"
    if service:   # keep the first original once, install, restart, and make sure it stays up
        cmd = (f"sudo cp -n {path} {path}.orig 2>/dev/null; sudo install -m 644 {tmp_remote} {path} && "
               f"sudo systemctl restart {service} && sleep 2 && systemctl is-active {service} "
               f"|| (sudo journalctl -u {service} -n 8 --no-pager; exit 1)")
    else:
        cmd = f"cp {tmp_remote} {path} && {restart}"
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(code)
        tmp = f.name
    try:
        subprocess.run([*pre, "scp", "-P", port, *opts, tmp, f"{dest}:{tmp_remote}"], check=True, timeout=20, capture_output=True)
        r = subprocess.run([*pre, "ssh", "-p", port, *opts, dest, cmd], timeout=30, capture_output=True, text=True)
        if r.returncode != 0:
            raise OSError(f"program did not start on the Pi: {(r.stdout + r.stderr).strip()[-600:]}")
    finally:
        Path(tmp).unlink(missing_ok=True)


def _pi_connection(name: str, ssh: dict):
    dest = f"{ssh.get('user', 'pi')}@{ssh['host']}"
    opts = ["-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=accept-new"]
    pw = ssh.get("password_file")
    pw = Path(pw).expanduser() if pw else None
    pre = ["sshpass", "-f", str(pw)] if pw and pw.is_file() else []
    if not pre:
        opts += ["-o", "BatchMode=yes"]   # key-based login
    return dest, ssh.get("path", f"~/{name}"), str(ssh.get("port", 22)), opts, pre
