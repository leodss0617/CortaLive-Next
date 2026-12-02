#!/usr/bin/env python3
"""Prepare, back up and transactionally update the reviewed Termux runtime files."""
from __future__ import annotations

import ast
import hashlib
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

OPTIONAL_RUNTIME_FILES = frozenset({
    "core/dynamic_layout.py", "assets/platform/Kick.com_icon_logo.png",
    "assets/platform/Twitch_icon_2012.png", "assets/platform/Tiktok_icon.png",
    "core/heavy_work.py", "core/resource_mode.py", "core/disk_guard.py", "core/clip_series.py",
    "core/runtime_revision.txt", "publisher_local/__init__.py", "publisher_local/hybrid_client.py",
    "publisher_local/hybrid_remote.py", "publisher_local/hybrid_sync.py",
    "publisher_local/hybrid_sync_worker.py", "publisher_local/export_registry.py",
})

RUNTIME_FILES = (
    "core/__init__.py",
    "core/clip_source.py",
    "core/dynamic_layout.py",
    "core/runtime_revision.txt",
    "core/engine.py",
    "core/heavy_work.py",
    "core/resource_mode.py",
    "core/layout_v3.py",
    "core/camera_single.py",
    "core/capture_v26.py",
    "core/channel_monitor.py",
    "web/app.js",
    "web/index.html",
    "web/style.css",
    "core/codespaces_control.py",
    "core/codespaces_proxy.py",
    "core/context_v27.py",
    "core/legacy_top_v29.py",
    "core/render_queue_v28.py",
    "core/clip_series.py",
    "core/disk_guard.py",
    "core/speaker.py",
    "core/webcam.py",
    "core/webcam_ffmpeg.py",
    "core/webcam_rect_v27.py",
    "publisher_local/__init__.py",
    "publisher_local/queue_local.py",
    "publisher_local/context_worker.py",
    "publisher_local/gemini_worker.py",
    "publisher_local/ui_api.py",
    "publisher_local/hybrid_client.py",
    "publisher_local/hybrid_remote.py",
    "publisher_local/hybrid_sync.py",
    "publisher_local/hybrid_sync_worker.py",
    "publisher_local/context_audio.py",
    "publisher_local/metadata.py",
    "publisher_local/zernio_send.py",
    "publisher_local/visual_context.py",
    "publisher_local/safe_caption.py",
    "publisher_local/refine_audio.py",
    "publisher_local/local_writer.py",
    "publisher_local/gemini_api.py",
    "publisher_local/requirements-timezone.txt",
    "publisher_local/context_service.sh",
    "scripts/termux-server.sh",
    "scripts/termux-watchdog.sh",
    "scripts/export-watcher.sh",
    "scripts/export-clips.py",
    "publisher_local/export_registry.py",
    "scripts/termux-boot-entry.sh",
    "assets/clipesdss_logo.png",
    "assets/brand_strip.png",
    "assets/platform/Kick.com_icon_logo.png",
    "assets/platform/Twitch_icon_2012.png",
    "assets/platform/Tiktok_icon.png",
)


PUBLISHER_RUNTIME_FILES = (
    "core/dynamic_layout.py", "core/clip_source.py", "core/heavy_work.py", "core/resource_mode.py", "core/disk_guard.py",
    "core/clip_series.py", "publisher_local/__init__.py",
    "publisher_local/queue_local.py", "publisher_local/context_worker.py",
    "publisher_local/context_audio.py", "publisher_local/metadata.py",
    "publisher_local/zernio_send.py", "publisher_local/visual_context.py",
    "publisher_local/safe_caption.py", "publisher_local/refine_audio.py",
    "publisher_local/local_writer.py", "publisher_local/gemini_api.py",
    "publisher_local/gemini_worker.py", "publisher_local/ui_api.py",
    "publisher_local/hybrid_client.py", "publisher_local/hybrid_remote.py",
    "publisher_local/hybrid_sync.py", "publisher_local/hybrid_sync_worker.py",
    "publisher_local/export_registry.py",
    "publisher_local/context_service.sh",
    "publisher_local/requirements-timezone.txt",
)
OPTIONAL_PUBLISHER_FILES = frozenset({
    "core/dynamic_layout.py",
    "core/heavy_work.py", "core/resource_mode.py", "core/disk_guard.py", "core/clip_series.py",
    "core/runtime_revision.txt", "publisher_local/__init__.py", "publisher_local/hybrid_client.py",
    "publisher_local/hybrid_remote.py", "publisher_local/hybrid_sync.py",
    "publisher_local/hybrid_sync_worker.py", "publisher_local/export_registry.py",
})




def wait_for_runtime_shutdown(process_alive, health_alive, timeout=15, interval=0.25,
                              sleep=time.sleep, monotonic=time.monotonic) -> bool:
    deadline=monotonic()+max(0.0,float(timeout))
    while True:
        try:
            process=bool(process_alive());health=bool(health_alive())
        except Exception:
            return False
        if not process and not health:return True
        remaining=deadline-monotonic()
        if remaining<=0:return False
        sleep(min(max(0.01,float(interval)),remaining))


def validate_runtime_health(payload, expected_version=None, expected_revision=None) -> bool:
    supported={"2.8.0","2.8.1"}
    if not isinstance(payload,dict):return False
    version_ok=(payload.get("version") in supported if expected_version is None
                else payload.get("version")==expected_version)
    return (payload.get("ok") is True and version_ok
            and payload.get("hybrid_protocol") == 1
            and payload.get("hybrid_config") is True
            and isinstance(payload.get("revision"),str) and bool(payload["revision"])
            and (expected_revision is None or payload.get("revision") == expected_revision))

def files_for(name="runtime"):
    if name in (None, "runtime"):
        return RUNTIME_FILES, OPTIONAL_RUNTIME_FILES, "runtime"
    if name == "publisher":
        return PUBLISHER_RUNTIME_FILES, OPTIONAL_PUBLISHER_FILES, "publisher"
    raise ValueError("manifesto desconhecido")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_contract(engine: str, layout: str, dynamic: str | None = None) -> None:
    engine_tree = ast.parse(engine, filename="core/engine.py")
    layout_tree = ast.parse(layout, filename="core/layout_v3.py")

    def function(tree: ast.AST, name: str) -> ast.FunctionDef:
        matches = [node for node in tree.body
                   if isinstance(node, ast.FunctionDef) and node.name == name]
        if len(matches) != 1:
            raise ValueError(f"{name} ausente ou ambígua")
        return matches[0]

    ffmpeg_filter = function(engine_tree, "ffmpeg_filter")
    filter_graph = function(layout_tree, "filter_graph")
    for node, name in ((ffmpeg_filter, "ffmpeg_filter"),
                       (filter_graph, "filter_graph")):
        args = {arg.arg for arg in node.args.posonlyargs + node.args.args
                + node.args.kwonlyargs}
        if not {"layout_mode", "focus_tracks", "duration", "start", "face_track"} <= args:
            raise ValueError(f"contrato Termux incompleto em {name}")
        if "single_camera" in args:
            raise ValueError(f"argumento incompatível em {name}")

    render_clip = function(engine_tree, "render_clip")
    calls = [node for node in ast.walk(render_clip)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
             and node.func.id == "ffmpeg_filter"]
    if not calls and dynamic is not None:
        tree=ast.parse(dynamic,filename="core/dynamic_layout.py")
        for name,required in (("analyze",{"source","start","duration","cameras","lines","preference","cancel_event","audio_path","context"}),("graph",{"plan","w","h","subtitles","brand"}),("make_brand",{"assets","scratch","plan","name","title"})):
            node=function(tree,name)
            args={arg.arg for arg in node.args.posonlyargs+node.args.args+node.args.kwonlyargs}
            if not required<=args:raise ValueError("contrato dinâmico incompleto em "+name)
        dynamic_calls=[node for node in ast.walk(render_clip) if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name) and node.func.value.id=="dynamic_layout"]
        for name,required in (("graph",{"subtitles"}),("analyze",{"audio_path","context"}),("make_brand",set())):
            match=[n for n in dynamic_calls if n.func.attr==name]
            if len(match)!=1 or not required<={k.arg for k in match[0].keywords}:raise ValueError("render_clip não passa o contrato dinâmico: "+name)
        return
    if len(calls) != 1:
        raise ValueError("chamada de ffmpeg_filter ausente ou ambígua em render_clip")
    keywords = {keyword.arg for keyword in calls[0].keywords}
    if not {"layout_mode", "focus_tracks", "duration", "start", "face_track"} <= keywords:
        raise ValueError("render_clip não passa o contrato oficial")
    if "single_camera" in keywords:
        raise ValueError("render_clip ainda usa argumento incompatível")


def prepare(sync: Path, stage: Path, manifest="runtime") -> None:
    files, _, _ = files_for(manifest)
    engine = (sync / "core/engine.py").read_text(encoding="utf-8")
    layout = (sync / "core/layout_v3.py").read_text(encoding="utf-8")
    dynamic_path=sync / "core/dynamic_layout.py"
    verify_contract(engine, layout, dynamic_path.read_text(encoding="utf-8") if dynamic_path.is_file() else None)
    stage.mkdir(parents=True, exist_ok=False)
    for relative in files:
        source = sync / relative
        if not source.is_file() or source.is_symlink():
            raise ValueError(f"arquivo de runtime ausente ou irregular: {relative}")
        target = stage / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def backup(live: Path, backup_root: Path, manifest="runtime") -> Path:
    files, optional, manifest_name = files_for(manifest)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = backup_root / f"termux-runtime-{stamp}-{os.getpid()}"
    backup_dir.mkdir(parents=True, exist_ok=False)
    sums = []
    absent = []
    for relative in files:
        source = live / relative
        if source.is_symlink():
            raise ValueError(f"arquivo instalado ausente ou irregular: {relative}")
        if not source.is_file():
            if relative in optional:
                absent.append(relative)
                continue
            raise ValueError(f"arquivo instalado ausente ou irregular: {relative}")
        target = backup_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        sums.append(f"{sha256(target)}  {relative}")
    (backup_dir / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    (backup_dir / ".absent-runtime-files").write_text("\n".join(absent) + "\n", encoding="utf-8")
    (backup_dir / ".runtime-manifest").write_text(manifest_name + "\n", encoding="utf-8")
    return backup_dir


def _replace(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.name}.", delete=False) as tmp:
        temporary = Path(tmp.name)
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def rollback(live: Path, backup_dir: Path) -> None:
    marker = backup_dir / ".absent-runtime-files"
    absent = {line for line in marker.read_text(encoding="utf-8").splitlines() if line} if marker.is_file() else set()
    manifest_marker=backup_dir/".runtime-manifest"
    manifest=manifest_marker.read_text(encoding="utf-8").strip() if manifest_marker.is_file() else "runtime"
    files,optional,_=files_for(manifest)
    if absent - optional or absent - set(files):
        raise ValueError("manifesto de ausência inválido")
    for relative in files:
        target = live / relative
        if relative in absent:
            target.unlink(missing_ok=True)
            continue
        source = backup_dir / relative
        if source.is_file():
            _replace(source, target)


def install(stage: Path, live: Path, backup_dir: Path) -> None:
    marker=backup_dir/".runtime-manifest"
    files,_,_=files_for(marker.read_text(encoding="utf-8").strip() if marker.is_file() else "runtime")
    try:
        for relative in files:
            source = stage / relative
            if not source.is_file():
                raise ValueError(f"candidato incompleto: {relative}")
            _replace(source, live / relative)
    except Exception:
        rollback(live, backup_dir)
        raise


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        raise SystemExit("Uso: termux_runtime_sync.py prepare|backup|install|rollback ...")
    command = argv[1]
    if command == "prepare" and len(argv) in (4,5):
        prepare(Path(argv[2]), Path(argv[3]), argv[4] if len(argv)==5 else "runtime")
    elif command == "backup" and len(argv) in (4,5):
        print(backup(Path(argv[2]), Path(argv[3]), argv[4] if len(argv)==5 else "runtime"))
    elif command == "install" and len(argv) == 5:
        install(Path(argv[2]), Path(argv[3]), Path(argv[4]))
    elif command == "rollback" and len(argv) == 4:
        rollback(Path(argv[2]), Path(argv[3]))
    else:
        raise SystemExit("Argumentos inválidos para " + command)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except (OSError, ValueError, SyntaxError) as error:
        print("BLOQUEADO: " + str(error), file=sys.stderr)
        raise SystemExit(2)
