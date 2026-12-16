"""Construcción de reportes gerenciales e indicadores del panel de inicio."""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List

from sitrado.extensions import db
from sitrado.models import (
    ESTADOS_ABIERTOS,
    ESTADOS_EXPEDIENTE,
    ESTADOS_RESUELTOS,
    Expediente,
    Oficina,
    TipoProcedimiento,
)
from sitrado.security import filtrar_por_alcance
from sitrado.services.plazos import dias_habiles_entre, feriados_activos


# ---------------------------------------------------------------------------
# Filtros comunes
# ---------------------------------------------------------------------------
def _parse_fecha(valor: str):
    try:
        return datetime.strptime(valor, "%Y-%m-%d").date() if valor else None
    except ValueError:
        return None


def leer_filtros(args, usuario) -> dict:
    filtros = {
        "fecha_inicio": _parse_fecha(args.get("fecha_inicio", "")),
        "fecha_fin": _parse_fecha(args.get("fecha_fin", "")),
        "oficina_id": args.get("oficina_id", type=int),
        "tupa_id": args.get("tupa_id", type=int),
        "estado": args.get("estado", "") if args.get("estado") in dict(ESTADOS_EXPEDIENTE) else "",
        "modalidad": args.get("modalidad", "") if args.get("modalidad") in ("virtual", "presencial") else "",
    }
    if filtros["fecha_inicio"] and filtros["fecha_fin"] and filtros["fecha_inicio"] > filtros["fecha_fin"]:
        filtros["fecha_inicio"], filtros["fecha_fin"] = filtros["fecha_fin"], filtros["fecha_inicio"]
    if usuario.rol == "jefe_oficina":
        filtros["oficina_id"] = usuario.oficina_id
    return filtros


def filtros_como_texto(filtros: dict) -> str:
    partes = [
        f"Del {filtros['fecha_inicio'].strftime('%d/%m/%Y') if filtros['fecha_inicio'] else 'inicio'}"
        f" al {filtros['fecha_fin'].strftime('%d/%m/%Y') if filtros['fecha_fin'] else date.today().strftime('%d/%m/%Y')}"
    ]
    if filtros.get("oficina_id"):
        oficina = db.session.get(Oficina, filtros["oficina_id"])
        partes.append(f"Oficina: {oficina.sigla if oficina else '-'}")
    if filtros.get("tupa_id"):
        tupa = db.session.get(TipoProcedimiento, filtros["tupa_id"])
        partes.append(f"Procedimiento: {tupa.codigo if tupa else '-'}")
    if filtros.get("estado"):
        partes.append(f"Estado: {dict(ESTADOS_EXPEDIENTE)[filtros['estado']]}")
    if filtros.get("modalidad"):
        partes.append(f"Modalidad: {filtros['modalidad'].capitalize()}")
    return " · ".join(partes)


def filtros_para_url(filtros: dict) -> dict:
    salida = {}
    for clave, valor in filtros.items():
        if valor:
            salida[clave] = valor.strftime("%Y-%m-%d") if isinstance(valor, date) else valor
    return salida


def consultar_expedientes(filtros: dict, usuario) -> List[Expediente]:
    query = Expediente.query.filter(Expediente.activo.is_(True))
    if usuario.rol in ("jefe_oficina", "servidor", "ciudadano"):
        query = filtrar_por_alcance(query, usuario)
    if filtros.get("oficina_id"):
        query = query.filter(Expediente.oficina_actual_id == filtros["oficina_id"])
    if filtros.get("tupa_id"):
        query = query.filter(Expediente.tipo_procedimiento_id == filtros["tupa_id"])
    if filtros.get("estado"):
        query = query.filter(Expediente.estado == filtros["estado"])
    if filtros.get("modalidad"):
        query = query.filter(Expediente.modalidad == filtros["modalidad"])
    if filtros.get("fecha_inicio"):
        query = query.filter(Expediente.fecha_registro >= datetime.combine(filtros["fecha_inicio"], datetime.min.time()))
    if filtros.get("fecha_fin"):
        query = query.filter(Expediente.fecha_registro <= datetime.combine(filtros["fecha_fin"], datetime.max.time()))
    return query.order_by(Expediente.fecha_registro.desc()).all()


# ---------------------------------------------------------------------------
# Definición de reportes
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Reporte:
    clave: str
    titulo: str
    descripcion: str
    icono: str
    columnas: tuple
    construir: Callable
    numericas: tuple = ()


def _resuelto(exp) -> bool:
    """Concluido con respuesta: excluye los archivados por abandono (sin respuesta emitida)."""
    return exp.estado in ESTADOS_RESUELTOS and bool(exp.respuesta_final)


def _dias_habiles_atencion(exp: Expediente, feriados) -> int:
    fin = (exp.fecha_cierre or datetime.now()).date()
    return dias_habiles_entre(exp.fecha_registro.date(), fin, feriados)


def _rep_pendientes(expedientes, feriados) -> List[list]:
    grupos: Dict[str, dict] = OrderedDict()
    for exp in sorted(expedientes, key=lambda e: e.oficina_actual.nombre):
        g = grupos.setdefault(exp.oficina_actual.sigla, {
            "oficina": exp.oficina_actual.nombre, "total": 0, "pendientes": 0,
            "en_plazo": 0, "por_vencer": 0, "vencido": 0, "resueltos": 0,
        })
        g["total"] += 1
        if exp.estado in ESTADOS_ABIERTOS:
            g["pendientes"] += 1
            g[exp.estado_plazo] += 1
        elif _resuelto(exp):
            g["resueltos"] += 1
    filas = [
        [g["oficina"], g["total"], g["pendientes"], g["en_plazo"], g["por_vencer"], g["vencido"], g["resueltos"],
         round(g["vencido"] * 100 / g["pendientes"], 1) if g["pendientes"] else 0.0]
        for g in grupos.values()
    ]
    return sorted(filas, key=lambda f: (-f[5], -f[2]))


def _rep_tiempos(expedientes, feriados) -> List[list]:
    grupos: Dict[str, dict] = OrderedDict()
    for exp in expedientes:
        if not _resuelto(exp):
            continue
        tp = exp.tipo_procedimiento
        g = grupos.setdefault(tp.codigo, {"tp": tp, "dias": [], "en_plazo": 0})
        dias = _dias_habiles_atencion(exp, feriados)
        g["dias"].append(dias)
        if dias <= tp.plazo_dias_habiles:
            g["en_plazo"] += 1
    filas = []
    for codigo, g in grupos.items():
        n = len(g["dias"])
        promedio = round(sum(g["dias"]) / n, 1)
        filas.append([
            codigo, g["tp"].nombre, g["tp"].oficina_destino.sigla, n, g["tp"].plazo_dias_habiles,
            promedio, min(g["dias"]), max(g["dias"]), round(g["en_plazo"] * 100 / n, 1),
        ])
    return sorted(filas, key=lambda f: f[0])


def _rep_tupa(expedientes, feriados) -> List[list]:
    grupos: Dict[str, dict] = OrderedDict()
    for exp in expedientes:
        tp = exp.tipo_procedimiento
        g = grupos.setdefault(tp.codigo, {
            "nombre": tp.nombre, "plazo": tp.plazo_dias_habiles, "virtual": 0, "presencial": 0,
            "pendientes": 0, "resueltos": 0, "anulados": 0, "total": 0,
        })
        g["total"] += 1
        g[exp.modalidad] += 1
        if exp.estado in ESTADOS_ABIERTOS:
            g["pendientes"] += 1
        elif _resuelto(exp):
            g["resueltos"] += 1
        else:
            g["anulados"] += 1
    total = sum(g["total"] for g in grupos.values()) or 1
    filas = [
        [c, g["nombre"], g["plazo"], g["virtual"], g["presencial"], g["pendientes"], g["resueltos"],
         g["anulados"], g["total"], round(g["total"] * 100 / total, 1)]
        for c, g in grupos.items()
    ]
    return sorted(filas, key=lambda f: -f[8])


def _rep_servidores(expedientes, feriados) -> List[list]:
    grupos: Dict[int, dict] = OrderedDict()
    for exp in expedientes:
        serv = exp.servidor_asignado
        if not serv:
            continue
        g = grupos.setdefault(serv.id, {
            "nombre": serv.nombre_completo, "oficina": serv.oficina.sigla if serv.oficina else "-",
            "asignados": 0, "en_curso": 0, "vencidos": 0, "resueltos": 0, "dias": [],
        })
        g["asignados"] += 1
        if exp.estado in ESTADOS_ABIERTOS:
            g["en_curso"] += 1
            g["vencidos"] += exp.estado_plazo == "vencido"
        elif _resuelto(exp):
            g["resueltos"] += 1
            g["dias"].append(_dias_habiles_atencion(exp, feriados))
    filas = [
        [g["nombre"], g["oficina"], g["asignados"], g["en_curso"], g["vencidos"], g["resueltos"],
         round(sum(g["dias"]) / len(g["dias"]), 1) if g["dias"] else "-",
         round(g["resueltos"] * 100 / g["asignados"], 1)]
        for g in grupos.values()
    ]
    return sorted(filas, key=lambda f: (-f[5], f[0]))


def _rep_detalle(expedientes, feriados) -> List[list]:
    return [
        [e.codigo, e.fecha_registro.strftime("%d/%m/%Y"), e.tipo_procedimiento.codigo,
         e.asunto, e.solicitante_nombre, e.modalidad.capitalize(), e.oficina_actual.sigla,
         e.estado_label, e.fecha_limite.strftime("%d/%m/%Y"), e.estado_plazo_label]
        for e in expedientes
    ]


REPORTES: Dict[str, Reporte] = OrderedDict(
    (r.clave, r)
    for r in (
        Reporte(
            "pendientes_vencidos", "Expedientes pendientes y vencidos por oficina",
            "Carga pendiente de cada oficina y semáforo de plazos TUPA.", "bi-hourglass-split",
            ("Oficina", "Total", "Pendientes", "En plazo", "Por vencer", "Vencidos", "Resueltos", "% vencido"),
            _rep_pendientes, numericas=(1, 2, 3, 4, 5, 6, 7),
        ),
        Reporte(
            "tiempo_atencion", "Tiempo promedio de atención",
            "Días hábiles reales de atención frente al plazo TUPA (expedientes resueltos).", "bi-stopwatch",
            ("Código", "Procedimiento", "Oficina", "Resueltos", "Plazo TUPA (d)", "Promedio (d)",
             "Mínimo (d)", "Máximo (d)", "% en plazo"),
            _rep_tiempos, numericas=(3, 4, 5, 6, 7, 8),
        ),
        Reporte(
            "por_procedimiento", "Expedientes por tipo de procedimiento",
            "Demanda por procedimiento TUPA y modalidad de ingreso.", "bi-diagram-3",
            ("Código", "Procedimiento", "Plazo (d)", "Virtual", "Presencial", "Pendientes",
             "Resueltos", "Anulados o abandonados", "Total", "% del total"),
            _rep_tupa, numericas=(2, 3, 4, 5, 6, 7, 8, 9),
        ),
        Reporte(
            "productividad", "Productividad por servidor",
            "Expedientes asignados, resueltos y vencidos por responsable.", "bi-people",
            ("Servidor", "Oficina", "Asignados", "En curso", "Vencidos", "Resueltos",
             "Prom. atención (d)", "% resuelto"),
            _rep_servidores, numericas=(2, 3, 4, 5, 6, 7),
        ),
        Reporte(
            "detalle", "Relación detallada de expedientes",
            "Listado completo de expedientes según los filtros aplicados.", "bi-list-ul",
            ("Código", "Registro", "TUPA", "Asunto", "Solicitante", "Modalidad", "Oficina",
             "Estado", "Fecha límite", "Plazo"),
            _rep_detalle,
        ),
    )
)


def construir_reporte(clave: str, expedientes) -> List[list]:
    return REPORTES[clave].construir(expedientes, feriados_activos())


# ---------------------------------------------------------------------------
# Indicadores del panel de inicio
# ---------------------------------------------------------------------------
def serie_ultimos_dias(expedientes, dias: int = 30) -> dict:
    hoy = date.today()
    etiquetas = [(hoy - timedelta(days=d)) for d in range(dias - 1, -1, -1)]
    ingresos = {d: 0 for d in etiquetas}
    resueltos = {d: 0 for d in etiquetas}
    for exp in expedientes:
        reg = exp.fecha_registro.date()
        if reg in ingresos:
            ingresos[reg] += 1
        if _resuelto(exp) and exp.fecha_cierre and exp.fecha_cierre.date() in resueltos:
            resueltos[exp.fecha_cierre.date()] += 1
    return {
        "labels": [d.strftime("%d/%m") for d in etiquetas],
        "ingresos": list(ingresos.values()),
        "resueltos": list(resueltos.values()),
    }


def estadisticas_panel(usuario) -> dict:
    query = filtrar_por_alcance(Expediente.query.filter(Expediente.activo.is_(True)), usuario)
    expedientes = query.order_by(Expediente.fecha_registro.desc()).all()
    abiertos = [e for e in expedientes if e.estado in ESTADOS_ABIERTOS]
    resueltos = [e for e in expedientes if _resuelto(e)]
    semaforo = {"en_plazo": 0, "por_vencer": 0, "vencido": 0}
    for exp in abiertos:
        semaforo[exp.estado_plazo] += 1
    en_plazo = sum(1 for e in resueltos if e.estado_plazo == "cerrado_en_plazo")
    feriados = feriados_activos()
    dias = [_dias_habiles_atencion(e, feriados) for e in resueltos]
    por_oficina: Dict[str, dict] = OrderedDict()
    for exp in abiertos:
        g = por_oficina.setdefault(exp.oficina_actual.sigla, {"en_plazo": 0, "por_vencer": 0, "vencido": 0})
        g[exp.estado_plazo] += 1
    alertas = sorted(
        (e for e in abiertos if e.estado_plazo in ("vencido", "por_vencer")), key=lambda e: e.fecha_limite
    )
    return {
        "total": len(expedientes),
        "abiertos": len(abiertos),
        "resueltos": len(resueltos),
        "observados": sum(1 for e in expedientes if e.estado == "observado"),
        "semaforo": semaforo,
        "cumplimiento_pct": round(en_plazo * 100 / len(resueltos), 1) if resueltos else 100.0,
        "promedio_dias": round(sum(dias) / len(dias), 1) if dias else 0,
        "virtual_pct": round(sum(1 for e in expedientes if e.modalidad == "virtual") * 100 / len(expedientes), 1)
        if expedientes else 0,
        "estados": {
            "labels": [label for _, label in ESTADOS_EXPEDIENTE],
            "values": [sum(1 for e in expedientes if e.estado == code) for code, _ in ESTADOS_EXPEDIENTE],
        },
        "oficinas": {
            "labels": list(por_oficina.keys()),
            "en_plazo": [g["en_plazo"] for g in por_oficina.values()],
            "por_vencer": [g["por_vencer"] for g in por_oficina.values()],
            "vencido": [g["vencido"] for g in por_oficina.values()],
        },
        "tendencia": serie_ultimos_dias(expedientes),
        "alertas": alertas[:8],
        "recientes": expedientes[:8],
        "mis_pendientes": [e for e in abiertos if e.servidor_asignado_id == usuario.id][:8],
    }
