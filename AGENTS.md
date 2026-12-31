# AGENTS.md — job-harbor

Reglas para agentes que trabajan en este repositorio. Complementa las instrucciones globales; el
estado de una iniciativa vive en el hub privado.

## Alcance

Motor de búsqueda y matching de ofertas (repo público). El perfil profesional vive en `guia-laboral`;
la configuración privada y el pipeline nocturno viven en `job-harbor-priv`. Este repositorio no
contiene datos personales ni credenciales.

## Ramas

- `main` es la única rama permanente y la única que se publica.
- Ramas cortas: `feat/<slug>`, `fix/<slug>`, `docs/<slug>` o `chore/<slug>`, en ASCII.

## Gate de verificación

- Gate rápido, obligatorio en cada unidad:
  `PYTHONPATH=src python -m unittest discover -s tests`
- No hay CI propia todavía. Si se añade, su run se suma a este gate.
- No hay E2E: es un CLI. No añadir Playwright ni navegadores a este repositorio.

## Datos y privacidad

- No commitear `.env`, credenciales, perfiles reales, `jobs.db` ni rutas personales.
- El repositorio es público: los ejemplos y fixtures deben ser sintéticos.

## Cierre

- Registrar comandos y resultados reales en el handoff del hub cuando el trabajo provenga de un slug.
- Actualizar el `README.md` si cambia el contrato de entrada, el flujo o los comandos.
