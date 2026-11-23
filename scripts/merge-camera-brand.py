#!/usr/bin/env python3
"""Integra somente a marca do modo câmera única, sem substituir funções locais.

Entrada: <engine.py local> <layout_v3.py local> <diretório temporário>
Saída: cópias preparadas (engine.py e layout_v3.py) no diretório temporário.
Aborta se a estrutura do código local não for reconhecida.
"""
import ast
import re
import sys
from pathlib import Path

MARKER = "# CORTALIVE_CAMERA_BRANDING_V1"


def insert_keyword_in_call(source, function, within=None, keyword="", expression=""):
    tree = ast.parse(source)
    nodes = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Name) or func.id != function:
            continue
        if within:
            parent = next((n for n in ast.walk(tree)
                           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                           and n.name == within
                           and n.lineno <= node.lineno <= n.end_lineno), None)
            if parent is None:
                continue
        nodes.append(node)
    if len(nodes) != 1:
        raise ValueError("Não encontrei uma chamada única de " + function)
    call = nodes[0]
    if any(k.arg == keyword for k in call.keywords):
        return source
    lines = source.splitlines(keepends=True)
    end_index = sum(len(x) for x in lines[:call.end_lineno - 1]) + call.end_col_offset
    if source[end_index - 1] != ')':
        raise ValueError("Formato inesperado da chamada " + function)
    before = source[:end_index - 1]
    tail = before.rstrip()
    delimiter = "" if tail.endswith((',', '(')) else ","
    indentation = " " * (call.col_offset + 4)
    addition = delimiter + "\n" + indentation + keyword + "=" + expression
    return source[:end_index - 1] + addition + source[end_index - 1:]


def append_parameter(source, function):
    pattern = re.compile(r"(^def " + re.escape(function) + r"\(([^)]*)\):)", re.MULTILINE | re.DOTALL)
    matches = list(pattern.finditer(source))
    if len(matches) != 1:
        raise ValueError("Assinatura desconhecida: " + function)
    match = matches[0]
    args = match.group(2)
    if "single_camera" in args:
        return source
    if "face_track" not in args:
        raise ValueError(function + " não aceita face_track no código local")
    args = args.rstrip()
    args += ("" if args.endswith(",") else ",") + "single_camera=False"
    return source[:match.start()] + "def " + function + "(" + args + "):" + source[match.end():]


def modify_layout(source):
    source = append_parameter(source, "filter_graph")
    if "socialicons" in source:
        if "single_camera" not in source:
            raise ValueError("Marca parcial detectada no layout")
        return source
    if source.count("    label='pre'") != 1 or "split_live =" not in source or "BRAND_STRIP" not in source:
        raise ValueError("Estrutura do layout local não reconhecida")
    block = """    """ + MARKER + """
    if with_logo and BRAND_STRIP.is_file() and (single_camera or bool(face_track)) and not split_live:
        icons_width=max(2,2*round(width*.34/2))
        margin=round(width*.04)
        graph+=(f';movie=brand_strip.png,crop=296:260:0:6,'
                f'scale={icons_width}:-2:flags=lanczos,format=rgba[socialicons];'
                f'[{label}][socialicons]overlay={margin}:H-h-{margin}:'
                f'format=auto[socialized]')
        label='socialized'
"""
    source=source.replace("    label='pre'\n","    label='pre'\n"+block,1)
    return source


def modify_engine(source):
    source = append_parameter(source, "ffmpeg_filter")
    source = insert_keyword_in_call(
        source, "filter_graph", within="ffmpeg_filter",
        keyword="single_camera", expression="single_camera")
    source = insert_keyword_in_call(
        source, "ffmpeg_filter", within="render_clip",
        keyword="single_camera",
        expression="(mode=='single' or (mode=='auto' and box is None and bool(face_track)))")
    return source


def main():
    if len(sys.argv)!=4:
        raise SystemExit("Uso: merge-camera-brand.py ENGINE LAYOUT STAGE_DIR")
    engine_path, layout_path, stage_path = map(Path,sys.argv[1:])
    stage_path.mkdir(parents=True,exist_ok=True)
    engine = modify_engine(engine_path.read_text(encoding="utf8"))
    layout = modify_layout(layout_path.read_text(encoding="utf8"))
    compile(engine,str(engine_path),"exec")
    compile(layout,str(layout_path),"exec")
    (stage_path/"engine.py").write_text(engine,encoding="utf8")
    (stage_path/"layout_v3.py").write_text(layout,encoding="utf8")
    print("Arquivos preparados e sintaxe validada. Nenhuma alteração no motor ativo.")


if __name__=="__main__":
    try:
        main()
    except (ValueError, SyntaxError, OSError) as error:
        print("BLOQUEADO: incompatibilidade com o código local:",error,file=sys.stderr)
        sys.exit(2)
