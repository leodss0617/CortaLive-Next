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
    tree = ast.parse(source)
    functions = [node for node in tree.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and node.name == "filter_graph"]
    if len(functions) != 1:
        raise ValueError("Não encontrei uma função filter_graph única")
    function = functions[0]
    args = function.args.posonlyargs + function.args.args + function.args.kwonlyargs
    if MARKER in source:
        if any(arg.arg == "single_camera" for arg in args) and "socialicons" in source:
            return source
        raise ValueError("Marca parcial detectada no layout")

    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    if "BRAND_STRIP" not in names:
        raise ValueError("Símbolo BRAND_STRIP não encontrado no layout")
    modes = []
    for node in ast.walk(function):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id in ("reaction", "split_live"):
                    modes.append(target.id)
    modes = list(dict.fromkeys(modes))
    if len(modes) != 1:
        raise ValueError("Modo de reação não reconhecido em filter_graph")
    literals = [node.value for node in ast.walk(function)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    if not any("[bottom]" in value for value in literals) or not any(
            "[top]" in value and "vstack=inputs=3" in value for value in literals):
        raise ValueError("Composição superior/inferior da reação não reconhecida")
    returns = [node for node in ast.walk(function) if isinstance(node, ast.Return)]
    nested_lines = {line for node in ast.walk(function)
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node is not function
                    for line in range(node.lineno, node.end_lineno + 1)}
    returns = [node for node in returns if node.lineno not in nested_lines]
    if len(returns) != 1:
        raise ValueError("Ponto de saída de filter_graph não é único")

    mode = modes[0]
    block = '''{MARKER}
if with_logo and BRAND_STRIP.is_file() and (single_camera or bool(face_track)) and not {mode}:
    icons_width=max(2,2*round(width*.34/2))
    margin=round(width*.04)
    graph+=(f';movie=brand_strip.png,crop=296:260:0:6,'
            f'scale={icons_width}:-2:flags=lanczos,format=rgba[socialicons];'
            f'[{{label}}][socialicons]overlay={{margin}}:H-h-{{margin}}:'
            f'format=auto[socialized]')
    label="socialized"
'''.replace("{MARKER}", MARKER).replace("{mode}", mode)
    lines = source.splitlines(keepends=True)
    offset = sum(len(line) for line in lines[:returns[0].lineno - 1])
    return_line = lines[returns[0].lineno - 1]
    indentation = return_line[:len(return_line) - len(return_line.lstrip())]
    block = "\n".join(indentation + line if line else line
                        for line in block.split("\n")) + "\n"
    return source[:offset] + block + source[offset:]


def modify_engine(source):
    source = append_parameter(source, "ffmpeg_filter")
    source = insert_keyword_in_call(
        source, "filter_graph", within="ffmpeg_filter",
        keyword="single_camera", expression="single_camera")
    tree = ast.parse(source)
    render = [node for node in tree.body
              if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
              and node.name == "render_clip"]
    if len(render) != 1:
        raise ValueError("Não encontrei uma função render_clip única")
    local_names = {node.id for node in ast.walk(render[0]) if isinstance(node, ast.Name)}
    local_names.update(arg.arg for arg in render[0].args.posonlyargs
                       + render[0].args.args + render[0].args.kwonlyargs)
    if "mode" in local_names and "box" in local_names and "face_track" in local_names:
        single_expression = "(mode=='single' or (mode=='auto' and box is None and bool(face_track)))"
    elif "render_mode" in local_names and "mode" in local_names and "face_track" in local_names:
        single_expression = "(render_mode=='single' and (mode=='single' or (mode=='auto' and bool(face_track))))"
    else:
        raise ValueError("Modo de câmera não reconhecido em render_clip")
    source = insert_keyword_in_call(
        source, "ffmpeg_filter", within="render_clip",
        keyword="single_camera", expression=single_expression)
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
