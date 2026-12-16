"""Pruebas unitarias del cómputo de plazos en días hábiles."""
from datetime import date

from sitrado.services.plazos import calcular_fecha_limite, dias_habiles_entre, es_dia_habil, feriados_activos


def test_omite_fines_de_semana():
    # Viernes 11/12/2026 + 3 días hábiles -> miércoles 16/12/2026
    assert calcular_fecha_limite(date(2026, 12, 11), 3, set()) == date(2026, 12, 16)


def test_omite_feriados_registrados():
    # Miércoles 23/12 + 2 hábiles: 24 (jue) y 25 (feriado) -> 28/12 (lunes)
    assert calcular_fecha_limite(date(2026, 12, 23), 2, {date(2026, 12, 25)}) == date(2026, 12, 28)


def test_presentacion_en_sabado_cuenta_desde_lunes():
    assert calcular_fecha_limite(date(2026, 12, 12), 1, set()) == date(2026, 12, 14)


def test_plazo_minimo_es_un_dia():
    assert calcular_fecha_limite(date(2026, 12, 14), 0, set()) == date(2026, 12, 15)


def test_dias_habiles_entre_fechas():
    assert dias_habiles_entre(date(2026, 12, 11), date(2026, 12, 16), set()) == 3
    assert dias_habiles_entre(date(2026, 12, 16), date(2026, 12, 11), set()) == 0


def test_es_dia_habil():
    assert es_dia_habil(date(2026, 12, 14), set())
    assert not es_dia_habil(date(2026, 12, 13), set())
    assert not es_dia_habil(date(2026, 12, 25), {date(2026, 12, 25)})


def test_feriados_desde_base_de_datos(app):
    assert date(2026, 12, 25) in feriados_activos()
    assert calcular_fecha_limite(date(2026, 12, 23), 2) == date(2026, 12, 28)
