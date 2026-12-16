"""Blueprints HTTP de SITRADO, agrupados por dominio funcional."""
from sitrado.blueprints import admin, auth, expedientes, panel, public, reportes

TODOS = (public.bp, auth.bp, panel.bp, expedientes.bp, reportes.bp, admin.bp)
