"""Authenticated PDF exports using the ten-column recipe print layout."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import zlib

import typst


# Only this static source is compiled. User strings enter as plain data.
_TEMPLATE = r'''
#let data = json(bytes(sys.inputs.at("recipe")))
#set document(title: data.title, author: "晨的小助手")
#set page(paper: "a4", margin: (x: 19.05mm, top: 25.4mm, bottom: 23mm))
#set text(font: "ChenRecipeSans", size: 8.64pt, lang: "zh")
#set par(leading: 2.46pt)
#let cell(value, cols: 1, rows: 1, horizontal: center) = table.cell(
  colspan: cols, rowspan: rows, align: horizontal + horizon, breakable: true,
  if value != none { text(str(value)) }
)
#let grid = data.layout
#let cells = (cell(grid.main_label),)
#for value in grid.main_slots { cells.push(cell(value)) }
#for group in grid.ingredient_groups {
  cells.push(cell(group.name, rows: 2))
  for item in group.items { cells.push(cell(item.name)) }
  for item in group.items { cells.push(cell(item.amount)) }
}
#cells.push(cell("步骤"))
#cells.push(cell("方法", cols: 9))
#for step in grid.print_steps {
  let method = step.method
  if step.principle != "" {
    if method != "" { method += "\n" }
    method += "原理：" + step.principle
  }
  cells.push(cell(step.title, horizontal: left))
  cells.push(cell(method, cols: 9, horizontal: left))
}
#let header = 1 + grid.ingredient_groups.len() * 2
#table(
  columns: (17.19mm,) * 10 + (0pt,), stroke: 0.75pt, inset: 0.8mm,
  rows: (auto,) * (header + 1 + grid.print_steps.len()),
  ..range(header + 1 + grid.print_steps.len()).map(y =>
    table.cell(x: 10, y: y, stroke: none, inset: 0pt,
      box(height: if y < header { 8.89mm } else if y == header { 11.68mm } else { 37.59mm }))
  ),
  ..cells,
)
'''.encode()


def recipe_pdf(name, layout):
    payload = json.dumps({'title': str(name), 'layout': layout}, ensure_ascii=False)
    with TemporaryDirectory(prefix='recipe-font-') as directory:
        source = Path(__file__).parent / 'fonts' / 'ChenRecipeSans.ttf.z'
        if not source.exists():
            source = Path(__file__).resolve().parents[2] / 'fonts' / 'ChenRecipeSans.ttf.z'
        (Path(directory) / 'ChenRecipeSans.ttf').write_bytes(zlib.decompress(source.read_bytes()))
        return typst.compile(_TEMPLATE, root=directory, font_paths=[directory],
                             ignore_system_fonts=True, sys_inputs={'recipe': payload})


if __name__ == '__main__' and sys.argv[1:] == ['--check']:
    layout = dict(main_label='原料', main_slots=[''] * 9, ingredient_groups=[], print_steps=[])
    if not recipe_pdf('测试', layout).startswith(b'%PDF-'):
        sys.exit(1)
elif __name__ == '__main__':
    sys.stdout.buffer.write(recipe_pdf(*json.load(sys.stdin.buffer)))
