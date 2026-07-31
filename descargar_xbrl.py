#!/usr/bin/env python3
"""Descarga reportes XBRL publicados por la Superfinanciera de Colombia."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qs, urljoin, urlparse
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup


BASE_URL = "https://www.superfinanciera.gov.co/SuperfinancieraNIIF/generic/"
LIST_URL = urljoin(BASE_URL, "SendingNiifAllList2.xhtml")
DETAIL_URL = urljoin(BASE_URL, "SendingNiifAllList4.xhtml")
SIMEV_API_URL = (
    "https://www.superfinanciera.gov.co/sfcservices/SIMEV2/"
    "emisores-inscritos-vigentes"
)
SIMEV_API_KEY = os.environ.get("SIMEV_API_KEY", "")
TIMEOUT = 60


class SFCError(RuntimeError):
    """Error esperado al consultar el portal."""


@dataclass(frozen=True)
class Entity:
    code: str
    name: str
    entity_type: str | None = None


@dataclass(frozen=True)
class Job:
    entity_name: str | None
    entity_code: str | None
    entity_type: str
    report_type: str
    year: int
    month: int
    scope: str
    output_name: str | None = None


def normalized(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text).strip().casefold()


def soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def view_state_from_html(html: str) -> str:
    field = soup(html).find("input", {"name": "javax.faces.ViewState"})
    if not field or not field.get("value"):
        raise SFCError("El portal no entregó el estado JSF esperado.")
    return str(field["value"])


def partial_updates(response: requests.Response) -> dict[str, str]:
    response.raise_for_status()
    try:
        root = ElementTree.fromstring(response.text)
    except ElementTree.ParseError as exc:
        raise SFCError("La Superfinanciera respondió en un formato inesperado.") from exc

    error = root.find(".//error-message")
    if error is not None and error.text:
        raise SFCError(f"Error del portal: {error.text.strip()}")

    return {
        update.attrib.get("id", ""): update.text or ""
        for update in root.findall(".//update")
    }


def updated_view_state(updates: dict[str, str], previous: str) -> str:
    return next(
        (value for key, value in updates.items() if "ViewState" in key),
        previous,
    )


def ajax_post(
    session: requests.Session,
    url: str,
    referer: str,
    data: dict[str, str],
) -> dict[str, str]:
    response = session.post(
        url,
        data=data,
        headers={
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": referer,
        },
        timeout=TIMEOUT,
    )
    return partial_updates(response)


def change_entity_type(
    session: requests.Session,
    referer: str,
    entity_type: str,
    view_state: str,
) -> str:
    updates = ajax_post(
        session,
        LIST_URL,
        referer,
        {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": "entityType",
            "javax.faces.partial.execute": "entityType",
            "javax.faces.partial.render": "entityType entityTypeCode",
            "javax.faces.behavior.event": "change",
            "javax.faces.partial.event": "change",
            "searchForm": "searchForm",
            "entityType_input": str(int(entity_type)),
            "j_idt19_collapsed": "false",
            "javax.faces.ViewState": view_state,
        },
    )
    return updated_view_state(updates, view_state)


def find_entities(entity_type: str, query: str) -> list[Entity]:
    with requests.Session() as session:
        page = session.get(LIST_URL, timeout=TIMEOUT)
        page.raise_for_status()
        page_soup = soup(page.text)
        option = page_soup.select_one(
            f'#entityType_input option[value="{int(entity_type)}"]'
        )
        if option is None:
            valid = [
                f"{item.get('value')}: {item.get_text(' ', strip=True)}"
                for item in page_soup.select("#entityType_input option[value]")
                if item.get("value")
            ]
            raise SFCError(
                "Tipo de entidad inválido. Valores disponibles:\n  "
                + "\n  ".join(valid)
            )

        view_state = change_entity_type(
            session, page.url, entity_type, view_state_from_html(page.text)
        )
        updates = ajax_post(
            session,
            LIST_URL,
            page.url,
            {
                "javax.faces.partial.ajax": "true",
                "javax.faces.source": "entityTypeCode",
                "javax.faces.partial.execute": "entityTypeCode",
                "javax.faces.partial.render": "entityTypeCode",
                "searchForm": "searchForm",
                "entityType_input": str(int(entity_type)),
                "entityTypeCode_query": query,
                "entityTypeCode_input": query,
                "j_idt19_collapsed": "false",
                "javax.faces.ViewState": view_state,
            },
        )

    result_html = updates.get("entityTypeCode", "")
    return [
        Entity(
            code=str(item["data-item-value"]),
            name=str(item["data-item-label"]),
            entity_type=str(int(entity_type)),
        )
        for item in soup(result_html).select(
            "li[data-item-value][data-item-label]"
        )
    ]


def find_simev_entities(entity_type: str, query: str) -> list[Entity]:
    if not SIMEV_API_KEY:
        raise SFCError(
            "Falta SIMEV_API_KEY en las variables de entorno para buscar entidades."
        )
    response = requests.get(
        f"{SIMEV_API_URL}/entidades",
        params={
            "nombre": query.strip(),
            "estado": "",
            "tipoEntidad": str(int(entity_type)),
        },
        headers={"api-key": SIMEV_API_KEY},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    try:
        data = response.json()
    except requests.exceptions.JSONDecodeError as exc:
        raise SFCError("SIMEV respondiÃ³ en un formato inesperado.") from exc
    if not isinstance(data, list):
        raise SFCError("SIMEV no entregÃ³ una lista de entidades.")

    entities: list[Entity] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        code = item.get("cdCodent")
        item_type = item.get("cdCotien")
        name = item.get("nmEntidad")
        if code is None or item_type is None or not name:
            continue
        entities.append(
            Entity(
                code=str(int(code)),
                name=str(name).strip(),
                entity_type=str(int(item_type)),
            )
        )
    return entities


def resolve_entity(entity_type: str, query: str) -> Entity:
    entities = find_simev_entities(entity_type, query) or find_entities(
        entity_type,
        query,
    )
    query_normalized = normalized(query)
    exact = [item for item in entities if normalized(item.name) == query_normalized]
    starts_with = [
        item for item in entities if normalized(item.name).startswith(query_normalized)
    ]
    contains = [
        item for item in entities if query_normalized in normalized(item.name)
    ]
    matches = exact or starts_with or contains

    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise SFCError(
            f"No se encontró una entidad que coincida con '{query}' "
            f"en el tipo {int(entity_type)}."
        )

    choices = "\n  ".join(f"{item.code}: {item.name}" for item in matches)
    raise SFCError(
        f"'{query}' coincide con varias entidades. Use --codigo-entidad:\n  {choices}"
    )


def button_source(page_soup: BeautifulSoup, label: str) -> str:
    for button in page_soup.select("button[id][onclick]"):
        if normalized(button.get_text(" ", strip=True)) == normalized(label):
            return str(button["id"])
    raise SFCError(f"No se encontró el botón '{label}' en el portal.")


def change_report_type(
    session: requests.Session,
    referer: str,
    report_type: str,
    view_state: str,
) -> tuple[str, str]:
    updates = ajax_post(
        session,
        DETAIL_URL,
        referer,
        {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": "reportType",
            "javax.faces.partial.execute": "reportType",
            "javax.faces.partial.render": (
                "reportType resultForm interBlock endBlock"
            ),
            "javax.faces.behavior.event": "change",
            "javax.faces.partial.event": "change",
            "searchForm": "searchForm",
            "reportType_input": report_type,
            "j_idt21_collapsed": "false",
            "javax.faces.ViewState": view_state,
        },
    )
    controls = updates.get("interBlock", "") + updates.get("endBlock", "")
    return updated_view_state(updates, view_state), controls


def validate_period(controls_html: str, report_type: str, year: int, month: int) -> None:
    controls = soup(controls_html)
    year_select = controls.select_one('select[id*="Year"]')
    month_select = controls.select_one('select[id*="Month"]')
    if year_select is None or month_select is None:
        raise SFCError("El portal no entregó los filtros de periodo.")

    years = {option.get("value") for option in year_select.select("option")}
    months = {option.get("value") for option in month_select.select("option")}
    month_value = f"{month:02d}"
    if str(year) not in years:
        raise SFCError(
            f"El año {year} no está disponible para reportes {report_type}."
        )
    if month_value not in months:
        available = ", ".join(sorted(value for value in months if value))
        raise SFCError(
            f"El mes {month_value} no está disponible. Meses válidos: {available}."
        )


def actual_report_type(job: Job) -> str:
    if job.report_type != "auto":
        return job.report_type
    return "cierre" if job.month == 12 else "intermedio"


def parse_period(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*([1-4])\s*q\s*(\d{4})\s*", value, re.I)
    if match:
        quarter = int(match.group(1))
        return int(match.group(2)), quarter * 3

    match = re.fullmatch(r"\s*(\d{4})-(0[369]|12)\s*", value)
    if match:
        return int(match.group(1)), int(match.group(2))

    raise SFCError(
        f"Periodo invalido '{value}'. Use formatos como 2q2024 o 2024-06."
    )


def period_label(year: int, month: int) -> str:
    if month not in (3, 6, 9, 12):
        raise SFCError("Los periodos trimestrales deben usar meses 03, 06, 09 o 12.")
    return f"{month // 3}q{year}"


def periods_between(start: str, end: str) -> list[tuple[int, int]]:
    start_year, start_month = parse_period(start)
    end_year, end_month = parse_period(end)
    start_index = start_year * 4 + (start_month // 3)
    end_index = end_year * 4 + (end_month // 3)
    if start_index > end_index:
        raise SFCError("--desde no puede ser posterior a --hasta.")

    periods: list[tuple[int, int]] = []
    for index in range(start_index, end_index + 1):
        year, quarter_zero_based = divmod(index - 1, 4)
        periods.append((year, (quarter_zero_based + 1) * 3))
    return periods


def safe_output_name(name: str) -> str:
    clean = Path(name.strip()).name
    if not clean:
        raise SFCError("El nombre de archivo no puede estar vacio.")
    if Path(clean).suffix.casefold() != ".xbrl":
        clean += ".xbrl"
    return clean


def scoped_output_name(name: str | None, scope: str, total: int) -> str | None:
    if not name:
        return None
    clean = safe_output_name(name)
    if total <= 1:
        return clean
    path = Path(clean)
    return f"{path.stem}_{scope}{path.suffix}"


def period_field_names(controls_html: str) -> tuple[str, str]:
    controls = soup(controls_html)
    year_select = controls.select_one('select[id*="Year"]')
    month_select = controls.select_one('select[id*="Month"]')
    if year_select is None or month_select is None:
        raise SFCError("No se pudieron identificar los campos del periodo.")
    return str(year_select["name"]), str(month_select["name"])


def scope_from_onclick(onclick: str) -> str:
    match = re.search(r"XBRLDialog([IC])", onclick)
    if not match:
        return "desconocido"
    return "individual" if match.group(1) == "I" else "consolidado"


def action_parts(onclick: str) -> tuple[str, str]:
    source = re.search(r'\bs:"([^"]+)"', onclick)
    render = re.search(r'\bu:"([^"]+)"', onclick)
    if not source or not render:
        raise SFCError("No se pudo interpretar una acción XBRL del portal.")
    return source.group(1), render.group(1)


def xbrl_actions(result_html: str, scope: str) -> list[tuple[str, str, str]]:
    actions: list[tuple[str, str, str]] = []
    for link in soup(result_html).select('a[onclick*="XBRLDialog"]'):
        onclick = str(link.get("onclick", ""))
        item_scope = scope_from_onclick(onclick)
        if scope != "ambos" and item_scope != scope:
            continue
        source, render = action_parts(onclick)
        actions.append((source, render, item_scope))
    return actions


def download_name(response: requests.Response, fallback: str) -> str:
    disposition = response.headers.get("Content-Disposition", "")
    match = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';]+)', disposition, re.I)
    name = match.group(1).strip() if match else fallback
    return Path(name).name


def download_name_from_url(url: str) -> str:
    path_values = parse_qs(urlparse(url).query).get("path", [])
    if not path_values:
        return ""
    encoded = path_values[0]
    encoded += "=" * (-len(encoded) % 4)
    try:
        decoded = base64.b64decode(encoded).decode("utf-8", errors="ignore")
    except (ValueError, UnicodeDecodeError):
        return ""
    return Path(decoded.removesuffix(".resp")).name


def filing_sequence(name: str) -> int:
    match = re.match(r"(\d+)_", name)
    return int(match.group(1)) if match else -1


def latest_urls_by_scope(urls: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    latest: dict[str, tuple[int, str, str]] = {}
    for url, item_scope in urls:
        sequence = filing_sequence(download_name_from_url(url))
        previous = latest.get(item_scope)
        if previous is None or sequence > previous[0]:
            latest[item_scope] = (sequence, url, item_scope)
    return [(url, item_scope) for _sequence, url, item_scope in latest.values()]


def record_key(record: dict[str, str]) -> tuple[str, str, str, str, str] | None:
    keys = ("codigo_entidad", "tipo_entidad", "reporte", "periodo", "alcance")
    values = tuple(str(record.get(key, "")) for key in keys)
    return values if all(values) else None


def latest_manifest_records(records: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    latest: dict[tuple[str, str, str, str, str], tuple[int, dict[str, str]]] = {}
    ungrouped: dict[str, dict[str, str]] = {}
    for record in records:
        key = record_key(record)
        if key is None:
            file_key = str(record.get("archivo", ""))
            if file_key:
                ungrouped[file_key] = record
            continue
        sequence = filing_sequence(Path(str(record.get("archivo", ""))).name)
        previous = latest.get(key)
        if previous is None or sequence > previous[0]:
            latest[key] = (sequence, record)
    return [record for _sequence, record in latest.values()] + list(ungrouped.values())


def is_xbrl_file(path: Path) -> bool:
    try:
        for _event, element in ElementTree.iterparse(path, events=("start",)):
            return element.tag.rsplit("}", 1)[-1] == "xbrl"
    except ElementTree.ParseError:
        return False
    return False


def save_download(
    session: requests.Session,
    url: str,
    output_dir: Path,
    overwrite: bool,
    output_name: str | None = None,
) -> tuple[Path, str]:
    with session.get(url, stream=True, timeout=TIMEOUT) as response:
        response.raise_for_status()
        fallback = f"reporte_{url.rsplit('=', 1)[-1][:20]}.xbrl"
        target = output_dir / (output_name or download_name(response, fallback))
        if target.exists() and not overwrite:
            return target, "existente"

        temporary = target.with_suffix(target.suffix + ".part")
        with temporary.open("wb") as file:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    file.write(chunk)
        temporary.replace(target)

    if not is_xbrl_file(target):
        target.unlink(missing_ok=True)
        raise SFCError(f"La respuesta descargada no parece ser XML/XBRL: {target.name}")
    return target, "descargado"


def download_job(
    job: Job,
    output_dir: Path,
    overwrite: bool = False,
) -> list[dict[str, str]]:
    if job.entity_code:
        entity = Entity(code=str(int(job.entity_code)), name=job.entity_name or "")
    elif job.entity_name:
        entity = resolve_entity(job.entity_type, job.entity_name)
    else:
        raise SFCError("Debe indicar entidad o código de entidad.")

    params = {
        "financialInstitutionCode": f"{int(entity.code):06d}",
        "financialInstitutionTypeCode": f"{int(job.entity_type):03d}",
    }
    session = requests.Session()
    try:
        page = session.get(DETAIL_URL, params=params, timeout=TIMEOUT)
        page.raise_for_status()
        page_soup = soup(page.text)
        detail_text = page_soup.select_one("#detailsTable")
        if detail_text is None:
            raise SFCError(
                "La combinación de código y tipo de entidad no existe en el portal."
            )
        displayed_name = " ".join(
            detail_text.get_text(" ", strip=True).split()
        )
        search_source = button_source(page_soup, "Buscar")
        view_state = view_state_from_html(page.text)
        report_type = actual_report_type(job)
        view_state, controls_html = change_report_type(
            session, page.url, report_type, view_state
        )
        validate_period(
            controls_html, report_type, job.year, job.month
        )
        year_field, month_field = period_field_names(controls_html)

        updates = ajax_post(
            session,
            DETAIL_URL,
            page.url,
            {
                "javax.faces.partial.ajax": "true",
                "javax.faces.source": search_source,
                "javax.faces.partial.execute": "@all",
                "javax.faces.partial.render": "resultForm",
                search_source: search_source,
                "searchForm": "searchForm",
                "reportType_input": report_type,
                year_field: str(job.year),
                month_field: f"{job.month:02d}",
                "j_idt21_collapsed": "false",
                "javax.faces.ViewState": view_state,
            },
        )
        view_state = updated_view_state(updates, view_state)
        result_html = updates.get("resultForm", "")
        actions = xbrl_actions(result_html, job.scope)
        if not actions:
            raise SFCError(
                f"No hay XBRL disponibles para {job.year}-{job.month:02d}, "
                f"alcance {job.scope}. Entidad: {displayed_name}"
            )

        urls: list[tuple[str, str]] = []
        for source, render, item_scope in actions:
            detail_updates = ajax_post(
                session,
                DETAIL_URL,
                page.url,
                {
                    "javax.faces.partial.ajax": "true",
                    "javax.faces.source": source,
                    "javax.faces.partial.execute": source,
                    "javax.faces.partial.render": render,
                    "resultForm": "resultForm",
                    source: source,
                    "javax.faces.ViewState": view_state,
                },
            )
            view_state = updated_view_state(detail_updates, view_state)
            for fragment in detail_updates.values():
                for link in soup(fragment).select(
                    'a[href*="downloadServlet.do"][href*="path="]'
                ):
                    urls.append((urljoin(BASE_URL, str(link["href"])), item_scope))

        output_dir.mkdir(parents=True, exist_ok=True)
        records: list[dict[str, str]] = []
        seen: set[str] = set()
        selected_urls = latest_urls_by_scope(urls)
        for url, item_scope in selected_urls:
            if url in seen:
                continue
            seen.add(url)
            target, status = save_download(
                session,
                url,
                output_dir,
                overwrite,
                scoped_output_name(job.output_name, item_scope, len(selected_urls)),
            )
            records.append(
                {
                    "archivo": str(target.resolve()),
                    "estado": status,
                    "entidad": entity.name or displayed_name,
                    "codigo_entidad": str(int(entity.code)),
                    "tipo_entidad": str(int(job.entity_type)),
                    "reporte": report_type,
                    "periodo": f"{job.year}-{job.month:02d}",
                    "alcance": item_scope,
                    "url": url,
                }
            )
        if not records:
            raise SFCError("El detalle no contenía enlaces XBRL descargables.")
        return records
    finally:
        session.close()


def job_from_mapping(data: dict[str, object]) -> Job:
    return Job(
        entity_name=str(data["entidad"]) if data.get("entidad") else None,
        entity_code=(
            str(data["codigo_entidad"]) if data.get("codigo_entidad") else None
        ),
        entity_type=str(data["tipo_entidad"]),
        report_type=str(data.get("reporte", "auto")),
        year=int(data["anio"]),
        month=int(data["mes"]),
        scope=str(data.get("alcance", "ambos")),
        output_name=(
            str(data["nombre_archivo"]) if data.get("nombre_archivo") else None
        ),
    )


def expand_job_mapping(data: dict[str, object]) -> list[Job]:
    if data.get("periodos") is not None:
        raw_periods = data["periodos"]
        if not isinstance(raw_periods, list) or not raw_periods:
            raise SFCError("'periodos' debe ser una lista no vacia.")
        periods = [parse_period(str(value)) for value in raw_periods]
    elif data.get("desde") or data.get("hasta"):
        if not data.get("desde") or not data.get("hasta"):
            raise SFCError("Use 'desde' y 'hasta' juntos para rangos.")
        periods = periods_between(str(data["desde"]), str(data["hasta"]))
    else:
        return [job_from_mapping(data)]

    expanded: list[Job] = []
    for year, month in periods:
        item = {**data, "anio": year, "mes": month}
        item.pop("periodos", None)
        item.pop("desde", None)
        item.pop("hasta", None)
        expanded.append(job_from_mapping(item))
    return expanded


def load_config(path: Path) -> tuple[Path | None, list[Job]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SFCError(f"No se pudo leer la configuración {path}: {exc}") from exc
    jobs_data = data.get("trabajos")
    if not isinstance(jobs_data, list) or not jobs_data:
        raise SFCError("La configuración debe contener una lista 'trabajos'.")
    configured_output = Path(str(data["salida"])) if data.get("salida") else None
    jobs: list[Job] = []
    for item in jobs_data:
        if not isinstance(item, dict):
            raise SFCError("Cada trabajo de configuracion debe ser un objeto.")
        jobs.extend(expand_job_mapping(item))
    return configured_output, jobs


def write_manifest(output_dir: Path, records: Iterable[dict[str, str]]) -> None:
    manifest = output_dir / "manifest.json"
    existing: list[dict[str, str]] = []
    if manifest.exists():
        try:
            loaded = json.loads(manifest.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = loaded
        except (OSError, json.JSONDecodeError):
            pass

    manifest.write_text(
        json.dumps(
            latest_manifest_records([*existing, *records]),
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def period_output_dir(base_output_dir: Path, job: Job) -> Path:
    quarter = (job.month - 1) // 3 + 1
    return base_output_dir / f"{quarter}q{job.year}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Descarga reportes XBRL del portal NIIF de la Superfinanciera."
    )
    parser.add_argument("--config", type=Path, help="Archivo JSON con varios trabajos.")
    parser.add_argument("--entidad", help="Texto para buscar la entidad.")
    parser.add_argument("--codigo-entidad", help="Código SFC, si ya lo conoce.")
    parser.add_argument("--tipo-entidad", help="Código del tipo de entidad, por ejemplo 1.")
    parser.add_argument(
        "--reporte",
        choices=("auto", "intermedio", "cierre"),
        default="auto",
    )
    parser.add_argument("--anio", type=int)
    parser.add_argument("--mes", type=int)
    parser.add_argument(
        "--periodos",
        nargs="+",
        help="Periodos trimestrales, por ejemplo: 1q2024 2q2024 2024-09.",
    )
    parser.add_argument("--desde", help="Primer periodo trimestral, por ejemplo 1q2024.")
    parser.add_argument("--hasta", help="Ultimo periodo trimestral, por ejemplo 4q2025.")
    parser.add_argument(
        "--alcance",
        choices=("individual", "consolidado", "ambos"),
        default="ambos",
    )
    parser.add_argument(
        "--salida",
        type=Path,
        default=Path(__file__).resolve().parent,
    )
    parser.add_argument(
        "--nombre-archivo",
        help="Nombre final del XBRL guardado, por ejemplo cemargos.xbrl.",
    )
    parser.add_argument(
        "--sobrescribir",
        action="store_true",
        help="Vuelve a descargar archivos que ya existen.",
    )
    parser.add_argument(
        "--listar-entidades",
        metavar="TEXTO",
        help="Busca entidades y muestra sus códigos sin descargar.",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.listar_entidades:
            if not args.tipo_entidad:
                parser.error("--listar-entidades requiere --tipo-entidad")
            entities = find_simev_entities(
                args.tipo_entidad,
                args.listar_entidades,
            ) or find_entities(args.tipo_entidad, args.listar_entidades)
            if not entities:
                print("No se encontraron entidades.")
                return 1
            for entity in entities:
                print(f"{entity.code:>6}  {entity.name}")
            return 0

        if args.config:
            configured_output, jobs = load_config(args.config)
            output_dir = configured_output or args.salida
        else:
            if args.periodos and (args.desde or args.hasta):
                parser.error("use --periodos o --desde/--hasta, no ambos")
            if args.periodos:
                periods = [parse_period(value) for value in args.periodos]
            elif args.desde or args.hasta:
                if not args.desde or not args.hasta:
                    parser.error("--desde y --hasta deben usarse juntos")
                periods = periods_between(args.desde, args.hasta)
            elif args.anio is not None and args.mes is not None:
                periods = [(args.anio, args.mes)]
            else:
                periods = []

            missing = [
                flag
                for flag, value in (
                    ("--tipo-entidad", args.tipo_entidad),
                    ("--anio/--mes, --periodos, o --desde/--hasta", periods),
                )
                if not value
            ]
            if not args.entidad and not args.codigo_entidad:
                missing.append("--entidad o --codigo-entidad")
            if missing:
                parser.error("faltan argumentos: " + ", ".join(missing))
            jobs = [
                Job(
                    entity_name=args.entidad,
                    entity_code=args.codigo_entidad,
                    entity_type=args.tipo_entidad,
                    report_type=args.reporte,
                    year=year,
                    month=month,
                    scope=args.alcance,
                    output_name=args.nombre_archivo,
                )
                for year, month in periods
            ]
            output_dir = args.salida

        failures = 0
        for index, job in enumerate(jobs, start=1):
            label = job.entity_name or f"código {job.entity_code}"
            job_output_dir = period_output_dir(output_dir, job)
            print(
                f"[{index}/{len(jobs)}] {label} - "
                f"{actual_report_type(job)} {period_label(job.year, job.month)}"
            )
            try:
                records = download_job(job, job_output_dir, args.sobrescribir)
                for record in records:
                    print(f"  {record['estado']}: {record['archivo']}")
                write_manifest(job_output_dir, records)
                print(
                    f"  Manifest actualizado: "
                    f"{(job_output_dir / 'manifest.json').resolve()}"
                )
            except (SFCError, requests.RequestException, OSError) as exc:
                failures += 1
                print(f"  ERROR: {exc}", file=sys.stderr)

        return 1 if failures else 0
    except (SFCError, requests.RequestException) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
