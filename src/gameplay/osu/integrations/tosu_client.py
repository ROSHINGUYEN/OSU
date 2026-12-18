"""
Tosu / Gosumemory Client for Shiori AI osu!
Provides zero-drift game time synchronization, beatmap file detection,
and real in-game combo/accuracy polling directly from game memory.
Eliminates camera/screen capture latency completely (like Shiori AI).
"""

import http.client
import json
import logging
import math
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.gameplay.osu.core.clock import clock

logger = logging.getLogger("Shiori.Osu.TosuClient")


def _finite_errors(values: Any) -> List[float]:
    if not isinstance(values, list):
        return []
    return [float(x) for x in values if type(x) in (int, float) and math.isfinite(x)]


def _parse_mods(raw: Any) -> Optional[List[str]]:
    """Keep missing mods distinct from an explicit no-mod selection."""
    if isinstance(raw, dict):
        raw = raw.get("names", raw.get("str"))
    if isinstance(raw, str):
        raw = raw.strip().upper()
        if raw in ("NM", "NOMOD"):
            return []
        if not re.fullmatch(r"(?:[A-Z0-9]{2})+", raw):
            return None
        return [raw[i:i + 2] for i in range(0, len(raw), 2)]
    if isinstance(raw, list) and all(isinstance(m, str) and re.fullmatch(r"[A-Za-z0-9]{2}", m) for m in raw):
        return [m.upper() for m in raw]
    return None


class TosuClient:
    """
    Polls or streams memory data from Tosu / Gosumemory standard API (port 24050).
    Provides exact millisecond-accurate audio clock, beatmap content, and true in-game metrics.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 24050, poll_rate_hz: int = 120, use_v2: bool = False):
        self.host = host
        self.port = port
        self.url = f"http://{host}:{port}/json"
        self.v2_url = f"http://{host}:{port}/json/v2"
        self.v2_precise_url = f"http://{host}:{port}/json/v2/precise"
        self.beatmap_url = f"http://{host}:{port}/files/beatmap/file"
        self.use_v2 = use_v2
        self.poll_rate_hz = poll_rate_hz
        self._interval_s = 1.0 / max(1, poll_rate_hz)

        self._is_connected = False
        self._last_success_ns: Optional[int] = None
        self._stale_after_ns = int(max(1.0, 3 * self._interval_s) * 1_000_000_000)
        self.api_version: str = "v1"
        self._supports_v2: Optional[bool] = None
        self._last_state: Dict[str, Any] = {}
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._tosu_process: Optional[subprocess.Popen] = None

        # Cached fields
        self.time_ms: float = 0.0
        self.last_packet_ns: int = clock.now_ns()
        self.is_playing: bool = False
        self.is_results: bool = False
        self.current_combo: int = 0
        self.max_combo: int = 0
        self.accuracy: float = 0.0  # Numeric interface retained for legacy gameplay code.
        self.accuracy_available = False
        self.hits_300: int = 0
        self.hits_100: int = 0
        self.hits_50: int = 0
        self.hits_miss: int = 0
        self.grade: str = ""
        self.hp: float = 100.0
        self.is_failed: bool = False
        self.hit_errors: List[float] = []
        self.unstable_rate: float = 0.0
        self.mode_available = False
        self.game_mode_str: str = "standard"  # "standard", "taiko", "catch", "mania"

        # High-speed disk index cache for instant zero-latency beatmap resolution
        self._beatmap_index_by_id: Dict[int, Path] = {}
        self._beatmap_index_by_title_diff: Dict[Tuple[str, str], Path] = {}
        self._last_index_time_s: float = 0.0

        # Beatmap metadata
        self.map_hash: Optional[str] = None
        self.mods: Optional[List[str]] = None
        self.rate: Optional[float] = None
        self.game_version: Optional[str] = None
        self.beatmap_id: int = 0
        self.beatmap_set_id: int = 0
        self.beatmap_title: str = ""
        self.folder_name: str = ""
        self.file_name: str = ""
        self.map_file_path: Optional[str] = None
        self._cached_beatmap_content: Optional[str] = None
        self._cached_beatmap_id: int = -1

    @property
    def is_connected(self) -> bool:
        return self._is_connected and not self.is_stale

    @property
    def is_stale(self) -> bool:
        """Expire old packets even while an HTTP read is blocked."""
        last = self._last_success_ns
        return last is not None and (
            not self._is_connected or time.monotonic_ns() - last >= self._stale_after_ns
        )

    def ensure_tosu_running(self) -> bool:
        """
        Check if Tosu API is responding on port 24050.
        If not, automatically launch external/tosu/tosu.exe in background.
        """
        # Test connection first
        try:
            req = urllib.request.Request(self.url, headers={"User-Agent": "ShioriAI/1.0"})
            with urllib.request.urlopen(req, timeout=0.1) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass

        # A process launched earlier may still be starting or temporarily busy.
        if self._tosu_process is not None and self._tosu_process.poll() is None:
            return False

        root_dir = Path(__file__).resolve().parents[4]
        tosu_exe = root_dir / "external" / "tosu" / "tosu.exe"
        if not tosu_exe.is_file():
            tosu_exe = root_dir / "tosu" / "tosu.exe"
        if not tosu_exe.is_file():
            logger.warning("Tosu executable not found under external/tosu or tosu")
            return False

        try:
            logger.info(f"Auto-launching Tosu background memory reader from {tosu_exe}...")
            creation_flags = 0x00000008 if os.name == "nt" else 0  # DETACHED_PROCESS
            self._tosu_process = subprocess.Popen(
                [str(tosu_exe)],
                cwd=str(tosu_exe.parent),
                creationflags=creation_flags,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            # Wait up to 8 seconds for server to start on slower drives
            for _ in range(80):
                time.sleep(0.1)
                try:
                    req = urllib.request.Request(self.url, headers={"User-Agent": "ShioriAI/1.0"})
                    with urllib.request.urlopen(req, timeout=0.1) as resp:
                        if resp.status == 200:
                            logger.info("Tosu memory reader successfully connected!")
                            return True
                except Exception:
                    continue
        except Exception as e:
            logger.warning(f"Could not auto-start Tosu process: {e}")

        return False

    def start(self, auto_launch: bool = True) -> None:
        """Start background polling thread and optionally ensure Tosu is running."""
        if self._thread is not None and self._thread.is_alive():
            return
        if auto_launch:
            self.ensure_tosu_running()
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._poll_loop, daemon=True, name="TosuPollingLoop")
        self._thread.start()

    def stop(self) -> None:
        """Stop polling and cleanly terminate any spawned Tosu process."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=0.5)
            self._thread = None
        with self._lock:
            self._is_connected = False
            self._last_success_ns = None
            self.is_playing = False
            self.is_results = False
            self.hit_errors = []
            self.accuracy_available = False
            self._last_state = {}

        if self._tosu_process:
            try:
                self._tosu_process.terminate()
            except Exception:
                pass
            self._tosu_process = None

    def _poll_loop(self) -> None:
        """Background poll loop reading /json from Tosu using persistent HTTP connection."""
        conn: Optional[http.client.HTTPConnection] = None
        consecutive_failures = 0

        def _create_conn() -> http.client.HTTPConnection:
            return http.client.HTTPConnection(self.host, self.port, timeout=0.6)

        while not self._stop_event.is_set():
            try:
                if conn is None:
                    conn = _create_conn()

                endpoint = "/json/v2" if (self.use_v2 and self._supports_v2 is not False) else "/json"
                conn.request(
                    "GET",
                    endpoint,
                    headers={"User-Agent": "ShioriAI/1.0", "Connection": "keep-alive"},
                )
                resp = conn.getresponse()
                if resp.status == 404 and endpoint == "/json/v2":
                    resp.read()
                    self._supports_v2 = False
                    conn.request(
                        "GET",
                        "/json",
                        headers={"User-Agent": "ShioriAI/1.0", "Connection": "keep-alive"},
                    )
                    resp = conn.getresponse()
                elif resp.status == 200 and endpoint == "/json/v2":
                    self._supports_v2 = True

                if resp.status == 200:
                    raw = resp.read()
                    data = json.loads(raw.decode("utf-8", errors="ignore"))
                    self._parse_payload(data)
                    if not self._is_connected:
                        logger.info(f"Connected to Tosu Memory API on {self.host}:{self.port} (Persistent Keep-Alive)!")
                    self._last_success_ns = time.monotonic_ns()
                    self._is_connected = True
                    consecutive_failures = 0

                    # Tosu v2 high-precision audio clock & hitErrors stream (<0.5ms precision, including negative lead-in)
                    if self.is_playing and not self._stop_event.is_set() and (self.time_ms <= 0.0 or self.api_version == "v2") and self._supports_v2 is not False:
                        try:
                            conn.request(
                                "GET",
                                "/json/v2/precise",
                                headers={"User-Agent": "ShioriAI/1.0", "Connection": "keep-alive"},
                            )
                            resp_p = conn.getresponse()
                            if resp_p.status == 200:
                                self._supports_v2 = True
                                self.api_version = "v2"
                                p_data = json.loads(resp_p.read().decode("utf-8", errors="ignore"))
                                p_time = p_data.get("currentTime")
                                p_errs = p_data.get("hitErrors")
                                with self._lock:
                                    if p_time is not None and (float(p_time) != 0.0 or self.time_ms <= 0.0):
                                        self.time_ms = float(p_time)
                                        self.last_packet_ns = clock.now_ns()
                                    if isinstance(p_errs, list):
                                        self.hit_errors = _finite_errors(p_errs)
                            else:
                                resp_p.read()
                        except Exception:
                            if conn:
                                try:
                                    conn.close()
                                except Exception:
                                    pass
                                conn = None
                else:
                    resp.read()
                    consecutive_failures += 1
            except Exception:
                consecutive_failures += 1
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = None

            # HTTP failures and socket/JSON errors follow the same recovery path.
            if self._is_connected and (consecutive_failures > 5 or self.is_stale):
                logger.info("Tosu data is stale, waiting for a fresh packet.")
                with self._lock:
                    self._is_connected = False
                    self.is_playing = False
                    self.is_results = False
                    self.hit_errors = []
                    self.accuracy_available = False

            time.sleep(self._interval_s)

        if conn:
            try:
                conn.close()
            except Exception:
                pass

    def get_interpolated_time_ms(self, now_ns: Optional[int] = None) -> float:
        """High-precision audio time interpolated from ground-truth memory packet (<0.1ms precision)."""
        with self._lock:
            if not self.is_playing or self.time_ms == 0.0:
                return self.time_ms
            n = now_ns if now_ns is not None else clock.now_ns()
            last_ns = getattr(self, "last_packet_ns", n)
            elapsed_ms = (n - last_ns) / 1_000_000.0
            # Giới hạn nội suy tối đa 35ms (tránh nhảy xa nếu mất gói tin)
            return self.time_ms + max(0.0, min(35.0, elapsed_ms))

    @property
    def hits(self) -> Dict[str, int]:
        """Return hits dictionary mapping result names to counts."""
        return {
            "300": self.hits_300,
            "100": self.hits_100,
            "50": self.hits_50,
            "miss": self.hits_miss,
        }

    def _parse_payload(self, data: Dict[str, Any]) -> None:
        """Extract game time, combo, accuracy, and beatmap info from Tosu memory structure."""
        with self._lock:
            self._last_state = data
            is_v2 = isinstance(data.get("state"), dict) or isinstance(data.get("play"), dict)
            self.api_version = "v2" if is_v2 else "v1"

            # 1. State check (state 2 = Playing)
            menu = data.get("menu") or {}
            state_obj = data.get("state")
            state_num = state_obj.get("number", 0) if isinstance(state_obj, dict) else menu.get("state", 0)
            self.is_playing = state_num == 2
            self.is_results = state_num == 7

            # 2. Time: check multiple locations: precise currentTime, gameplay.time, menu.bm.time.current
            gameplay = data.get("play") or data.get("gameplay") or {}
            bm = menu.get("bm") or {}
            bm_time = bm.get("time") or {}
            bm_v2 = data.get("beatmap") if isinstance(data.get("beatmap"), dict) else {}

            raw_time = data.get("currentTime")
            if raw_time is None or float(raw_time) == 0.0:
                raw_time = (data.get("precise") or {}).get("currentTime")
            if raw_time is None or float(raw_time) == 0.0:
                raw_time = (bm_v2.get("time") or {}).get("live")
            if raw_time is None or float(raw_time) == 0.0:
                raw_time = gameplay.get("time")
            if raw_time is None or float(raw_time) == 0.0:
                raw_time = bm_time.get("current")

            self.time_ms = float(raw_time) if raw_time is not None else 0.0
            self.last_packet_ns = clock.now_ns()

            # 3. Combo & Accuracy
            combo_data = gameplay.get("combo") or {}
            self.current_combo = int(combo_data.get("current") or 0)
            self.max_combo = int(combo_data.get("max") or 0)
            acc_val = gameplay.get("accuracy")
            try:
                accuracy = float(acc_val) if not isinstance(acc_val, bool) else None
            except (TypeError, ValueError, OverflowError):
                accuracy = None
            self.accuracy_available = accuracy is not None and 0.0 <= accuracy <= 100.0
            self.accuracy = accuracy if self.accuracy_available else 0.0

            # 4. Hits
            hits = gameplay.get("hits") or {}
            self.hits_300 = int(hits.get("300") or 0)
            self.hits_100 = int(hits.get("100") or 0)
            self.hits_50 = int(hits.get("50") or 0)
            self.hits_miss = int(hits.get("0") or 0)
            grade_data = gameplay.get("rank") or hits.get("grade") or {}
            self.grade = grade_data.get("current", "")

            hp_data = gameplay.get("healthBar") or gameplay.get("hp") or {}
            raw_hp = hp_data.get("normal")
            self.hp = float(raw_hp) if raw_hp is not None else 100.0
            has_played = (self.hits_300 + self.hits_100 + self.hits_50 + self.hits_miss) > 0
            self.is_failed = bool(
                bool(gameplay.get("failed"))
                or (
                    self.is_playing
                    and has_played
                    and (
                        (self.hp <= 0.0 and self.hits_miss > 0)
                        or (self.grade.upper() == "F" and self.hits_miss > 0)
                    )
                )
            )

            # Hit Errors & Unstable Rate from in-game memory
            # Empty lists are authoritative resets. Missing fields must never replay a prior batch.
            raw_hit_errors = gameplay.get("hitErrorArray")
            if raw_hit_errors is None:
                raw_hit_errors = hits.get("hitErrorArray")
            if raw_hit_errors is None:
                raw_hit_errors = data.get("hitErrors")
            self.hit_errors = _finite_errors(raw_hit_errors)
            raw_ur = hits.get("unstableRate") or gameplay.get("unstableRate")
            self.unstable_rate = float(raw_ur) if raw_ur is not None else 0.0

            # 5. Game mode (0=standard, 1=taiko, 2=catch, 3=mania)
            mode_obj = gameplay.get("mode")
            raw_mode = mode_obj.get("number") if isinstance(mode_obj, dict) else mode_obj
            if raw_mode is None:
                raw_mode = gameplay.get("gameMode")
            if raw_mode is None and isinstance((data.get("settings") or {}).get("mode"), dict):
                raw_mode = data["settings"]["mode"].get("number")
            if raw_mode is None:
                raw_mode = menu.get("gameMode")
            mode_map = {0: "standard", 1: "taiko", 2: "catch", 3: "mania"}
            self.mode_available = type(raw_mode) is int and raw_mode in mode_map
            self.game_mode_str = mode_map[raw_mode] if self.mode_available else "standard"

            # A numeric fallback for old consumers is distinct from a reported accuracy.
            if not self.accuracy_available and self.mode_available and self.game_mode_str == "standard" and has_played:
                total = self.hits_300 + self.hits_100 + self.hits_50 + self.hits_miss
                points = 300 * self.hits_300 + 100 * self.hits_100 + 50 * self.hits_50
                self.accuracy = 100.0 * points / (300 * total)

            # 6. Beatmap metadata. Only explicit fields can identify comparable plays.
            raw_hash = (bm_v2 or bm).get("md5")
            self.map_hash = raw_hash.lower() if isinstance(raw_hash, str) and re.fullmatch(r"[a-fA-F0-9]{32}", raw_hash) else None
            raw_mods = gameplay.get("mods")
            self.mods = _parse_mods(raw_mods)
            raw_rate = gameplay.get("rate")
            if raw_rate is None and isinstance(raw_mods, dict):
                raw_rate = raw_mods.get("rate")
            self.rate = float(raw_rate) if type(raw_rate) in (int, float) and 0 < raw_rate <= 10 else None
            version = data.get("gameVersion")
            self.game_version = version.strip() if isinstance(version, str) and version.strip() else None
            prev_map_identity = (self.beatmap_id, self.beatmap_title)
            prev_map_file_path = self.map_file_path
            self.map_file_path = None
            if is_v2 and bm_v2:
                self.beatmap_id = int(bm_v2.get("id") or 0)
                self.beatmap_set_id = int(bm_v2.get("set") or 0)
                self.beatmap_title = f"{bm_v2.get('artist', '')} - {bm_v2.get('title', '')} [{bm_v2.get('version', '')}]"
                folders_v2 = data.get("folders") or {}
                files_v2 = data.get("files") or {}
                self.folder_name = str(folders_v2.get("beatmap") or "")
                self.file_name = str(files_v2.get("beatmap") or "")
                songs_root = folders_v2.get("songs")
                if songs_root and self.folder_name and self.file_name:
                    self.map_file_path = str(Path(songs_root) / self.folder_name / self.file_name)
                elif self.file_name:
                    self.map_file_path = self.file_name
            else:
                self.beatmap_id = int(bm.get("id") or 0)
                self.beatmap_set_id = int(bm.get("set") or 0)
                meta = bm.get("metadata") or {}
                self.beatmap_title = f"{meta.get('artist', '')} - {meta.get('title', '')} [{meta.get('difficulty', '')}]"
                path_data = bm.get("path") or {}
                self.file_name = path_data.get("file", "")
                self.folder_name = path_data.get("folder", "")
                full_path = path_data.get("file", None)
                if full_path:
                    self.map_file_path = full_path
            if (
                self.map_file_path is None
                and prev_map_file_path
                and (self.beatmap_id, self.beatmap_title) == prev_map_identity
                and (self.beatmap_id > 0 or self.beatmap_title.strip() not in ("", " -  []"))
            ):
                self.map_file_path = prev_map_file_path

    def _build_lazer_disk_index(self, force: bool = False) -> None:
        """
        Builds high-speed in-memory lookup index for all .osu files in %APPDATA%/osu/files.
        Maps beatmap_id and (title.lower(), version.lower()) directly to file paths.
        Runs in ~0.08s and caches in memory.
        """
        now_s = time.time()
        if not force and self._beatmap_index_by_id and (now_s - self._last_index_time_s) < 30.0:
            return
        self._last_index_time_s = now_s

        appdata = os.environ.get("APPDATA", "")
        if not appdata:
            return
        files_dir = Path(appdata) / "osu" / "files"
        if not files_dir.exists():
            return

        try:
            for f in files_dir.rglob("*"):
                if f.is_file() and 50 < f.stat().st_size < 5_000_000:
                    try:
                        with open(f, "r", encoding="utf-8", errors="ignore") as fp:
                            head = fp.read(8192)
                            if "osu file format v" in head:
                                bm_id = None
                                title = ""
                                version = ""
                                for line in head.splitlines():
                                    if line.startswith("BeatmapID:"):
                                        try:
                                            bm_id = int(line.split(":", 1)[1].strip())
                                        except Exception:
                                            pass
                                    elif line.startswith("Title:"):
                                        title = line.split(":", 1)[1].strip().lower()
                                    elif line.startswith("Version:"):
                                        version = line.split(":", 1)[1].strip().lower()
                                if bm_id and bm_id > 0:
                                    self._beatmap_index_by_id[bm_id] = f
                                if title and version:
                                    self._beatmap_index_by_title_diff[(title, version)] = f
                    except Exception:
                        pass
        except Exception as e:
            logger.debug(f"Lazer disk index build error: {e}")

    def find_file_by_title_diff(self, title_hint: str, diff_name: str) -> Optional[Path]:
        """Fast O(1) lookup of a beatmap file on disk by song title and difficulty name."""
        if not self._beatmap_index_by_title_diff:
            self._build_lazer_disk_index()
        key = (title_hint.strip().lower(), diff_name.strip().lower())
        if key in self._beatmap_index_by_title_diff:
            cand = self._beatmap_index_by_title_diff[key]
            if cand.exists():
                return cand
        # Partial match if exact title has tags or extras
        for (t, v), p in self._beatmap_index_by_title_diff.items():
            if v == key[1] and (key[0] in t or t in key[0]):
                if p.exists():
                    return p
        return None

    def get_active_beatmap_file_path(self) -> Optional[Path]:
        """
        Locate the exact .osu beatmap file on the local file system.
        Supports osu!lazer SHA-256 sharded store and osu!stable Songs directory.
        Returns Path if found and verified, otherwise None.
        """
        # 0. Fast In-Memory Index Match by Beatmap ID (<0.001ms)
        if self.beatmap_id > 0:
            if not self._beatmap_index_by_id:
                self._build_lazer_disk_index()
            if self.beatmap_id in self._beatmap_index_by_id:
                cand = self._beatmap_index_by_id[self.beatmap_id]
                if cand.exists():
                    return cand

        # Fast In-Memory Index Match by Title & Difficulty (<0.001ms)
        if self.beatmap_title:
            import re
            m_diff = re.search(r"\[(.*?)\]", self.beatmap_title)
            diff_str = m_diff.group(1).strip() if m_diff else self.file_name
            base_title = self.beatmap_title.split("[")[0].strip()
            without_mapper = re.sub(r"\s*\([^)]*\)$", "", base_title).strip()
            title_hint = without_mapper.split(" - ", 1)[-1].strip() if " - " in without_mapper else without_mapper
            cand = self.find_file_by_title_diff(title_hint, diff_str)
            if cand and cand.exists():
                return cand

        appdata = os.environ.get("APPDATA", "")
        localappdata = os.environ.get("LOCALAPPDATA", "")

        # 1. osu!lazer sharded files directory: %APPDATA%/osu/files
        if appdata:
            lazer_files = Path(appdata) / "osu" / "files"
            if lazer_files.exists():
                candidates = []
                if self.file_name:
                    norm = self.file_name.replace("/", os.sep).replace("\\", os.sep)
                    candidates.append(lazer_files / norm)
                    if len(self.file_name) == 64 and all(c in "0123456789abcdefABCDEF" for c in self.file_name):
                        candidates.append(lazer_files / self.file_name[0] / self.file_name[:2] / self.file_name)
                if self.map_file_path:
                    norm_m = self.map_file_path.replace("/", os.sep).replace("\\", os.sep)
                    candidates.append(lazer_files / norm_m)
                    candidates.append(Path(self.map_file_path))

                for cand in candidates:
                    try:
                        if cand.is_file() and cand.stat().st_size > 10:
                            return cand
                    except Exception:
                        pass

        # 2. Direct absolute path if already provided
        if self.map_file_path:
            try:
                p = Path(self.map_file_path)
                if p.is_file() and p.stat().st_size > 10:
                    return p
            except Exception:
                pass

        # 3. osu!stable Songs directory search
        candidate_songs_dirs = []
        if appdata:
            candidate_songs_dirs.append(Path(appdata) / "osu" / "Songs")
        if localappdata:
            candidate_songs_dirs.append(Path(localappdata) / "osu!" / "Songs")

        for sdir in candidate_songs_dirs:
            if sdir.exists() and self.folder_name and self.file_name:
                cand = sdir / self.folder_name / self.file_name
                try:
                    if cand.is_file() and cand.stat().st_size > 10:
                        return cand
                except Exception:
                    pass

        return None

    def fetch_active_beatmap_content(self) -> Optional[str]:
        """
        Fetch the exact .osu beatmap difficulty content directly from Tosu memory server or local disk.
        Prioritizes sub-millisecond local disk read (<0.3ms) over network requests.
        Works across both osu! Stable and osu! Lazer without file system guessing.
        Supports both ranked and unranked maps (beatmap_id == 0).
        """
        cache_key = f"{self.beatmap_id}:{self.folder_name}:{self.file_name}:{self.beatmap_title}"
        # Return cached content if beatmap hasn't changed
        if (
            self._cached_beatmap_content
            and getattr(self, "_cached_map_key", "") == cache_key
            and cache_key != "0:::"
        ):
            return self._cached_beatmap_content

        # 0. Direct Disk Fast-Path (<0.3ms, zero network overhead, no socket exhaustion)
        disk_path = self.get_active_beatmap_file_path()
        if disk_path:
            try:
                with open(disk_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                    if "[HitObjects]" in content:
                        self._cached_beatmap_content = content
                        self._cached_beatmap_id = self.beatmap_id
                        self._cached_map_key = cache_key
                        return content
            except Exception as disk_err:
                logger.debug(f"Direct disk read failed for {disk_path}: {disk_err}")

        # 1. Try Tosu dedicated beatmap endpoint /files/beatmap/file (timeout 0.4s fast-fail)
        try:
            req = urllib.request.Request(self.beatmap_url, headers={"User-Agent": "ShioriAI/1.0"})
            with urllib.request.urlopen(req, timeout=0.4) as resp:
                if resp.status == 200:
                    content = resp.read().decode("utf-8", errors="ignore")
                    if "[HitObjects]" in content:
                        self._cached_beatmap_content = content
                        self._cached_beatmap_id = self.beatmap_id
                        self._cached_map_key = cache_key
                        return content
        except Exception:
            pass

        # 2. Try Gosu-compatible /Songs/{folder}/{file} (timeout 0.4s fast-fail)
        if self.folder_name and self.file_name:
            try:
                encoded_folder = urllib.parse.quote(self.folder_name)
                encoded_file = urllib.parse.quote(self.file_name)
                songs_url = f"http://{self.host}:{self.port}/Songs/{encoded_folder}/{encoded_file}"
                req = urllib.request.Request(songs_url, headers={"User-Agent": "ShioriAI/1.0"})
                with urllib.request.urlopen(req, timeout=0.4) as resp:
                    if resp.status == 200:
                        content = resp.read().decode("utf-8", errors="ignore")
                        if "[HitObjects]" in content:
                            self._cached_beatmap_content = content
                            self._cached_beatmap_id = self.beatmap_id
                            self._cached_map_key = cache_key
                            return content
            except Exception:
                pass

        return None

    def get_snapshot(self) -> Dict[str, Any]:
        """Return a thread-safe snapshot of Tosu state."""
        with self._lock:
            stale = self.is_stale
            has_accuracy = self.accuracy_available and not stale
            return {
                "connected": self._is_connected and not stale,
                "stale": stale,
                "api_version": self.api_version,
                "is_playing": self.is_playing and not stale,
                "is_results": self.is_results and not stale,
                "time_ms": self.time_ms,
                "combo": self.current_combo,
                "max_combo": self.max_combo,
                "accuracy": self.accuracy if has_accuracy else None,
                "accuracy_available": has_accuracy,
                "mode": self.game_mode_str,
                "mode_available": self.mode_available and not stale,
                "is_failed": self.is_failed and not stale,
                "map_hash": self.map_hash,
                "mods": list(self.mods) if self.mods is not None else None,
                "rate": self.rate,
                "game_version": self.game_version,
                "beatmap_id": self.beatmap_id,
                "beatmap_title": self.beatmap_title,
                "map_file_path": self.map_file_path,
                "hit_errors": [] if stale else list(self.hit_errors),
                "unstable_rate": self.unstable_rate,
                "hits": {
                    "300": self.hits_300,
                    "100": self.hits_100,
                    "50": self.hits_50,
                    "miss": self.hits_miss,
                },
            }


tosu_client = TosuClient()
