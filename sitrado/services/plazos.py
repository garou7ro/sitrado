"""Cómputo de plazos en días hábiles (Ley N.° 27444, TUO D.S. 004-2019-JUS, art. 145).

El plazo se cuenta a partir del día hábil siguiente a la recepción y excluye
sábados, domingos y los feriados registrados en la tabla ``feriados``.
"""
from datetime import date, timedelta
from typing import Iterable, Optional, Set

from sitrado.models import Feriado


def feriados_activos() -> Set[date]:
    return {f.fecha for f in Feriado.query.filter_by(activo=True).all()}


def es_dia_habil(dia: date, feriados: Iterable[date]) -> bool:
    return dia.weekday() < 5 and dia not in feriados


def calcular_fecha_limite(
    fecha_inicio: date, dias_habiles: int, feriados: Optional[Set[date]] = None
) -> date:
    """Suma ``dias_habiles`` hábiles a ``fecha_inicio`` (excluida)."""
    if feriados is None:
        feriados = feriados_activos()
    actual = fecha_inicio
    restantes = max(int(dias_habiles), 1)
    while restantes > 0:
        actual += timedelta(days=1)
        if es_dia_habil(actual, feriados):
            restantes -= 1
    return actual


def dias_habiles_entre(inicio: date, fin: date, feriados: Optional[Set[date]] = None) -> int:
    """Días hábiles transcurridos desde ``inicio`` (excluido) hasta ``fin`` (incluido)."""
    if feriados is None:
        feriados = feriados_activos()
    if fin <= inicio:
        return 0
    total = 0
    actual = inicio
    while actual < fin:
        actual += timedelta(days=1)
        if es_dia_habil(actual, feriados):
            total += 1
    return total
