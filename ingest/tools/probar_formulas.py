#!/usr/bin/env python3
"""Prueba el enriquecimiento de fórmulas de Docling (fase 4)."""
import os
os.environ["CUDA_VISIBLE_DEVICES"] = ""  # CPU
import time
from pathlib import Path
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions

pdf = Path.home() / "coriot_ia/data/piloto/IA613.pdf"
salida = Path.home() / "coriot_ia/data/evaluacion/extraccion/muestras"
for formulas in (False, True):
    opc = PdfPipelineOptions(do_ocr=False, do_table_structure=True, do_formula_enrichment=formulas)
    conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opc)})
    t0 = time.time()
    doc = conv.convert(str(pdf)).document
    t = time.time() - t0
    pag3 = doc.export_to_markdown(page_no=3)
    nombre = f"IA613_p3__docling_formulas_{'si' if formulas else 'no'}.txt"
    (salida / nombre).write_text(pag3, encoding="utf-8")
    sin_decodificar = doc.export_to_markdown().count("formula-not-decoded")
    print(f"fórmulas={'sí' if formulas else 'no'}: {t:.1f} s ({t / len(doc.pages):.1f} s/pág) · "
          f"fórmulas sin decodificar en el documento: {sin_decodificar}")
