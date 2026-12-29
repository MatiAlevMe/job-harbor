# AGENTS.md — job-harbor

Reglas para agentes que trabajan en este repositorio. Complementa las instrucciones globales; el
estado de una iniciativa vive en el hub privado.

## Alcance

Motor de búsqueda y matching de ofertas (repo público). El perfil profesional vive en `guia-laboral`;
la configuración privada y el pipeline nocturno viven en `job-harbor-priv`. Este repositorio no
contiene datos personales ni credenciales.

## Ramas e integración

- `main` es la única rama permanente y la única que se publica.
- Ramas cortas: `feat/<slug>`, `fix/<slug>`, `docs/<slug>` o `chore/<slug>`, en ASCII.
- Cada unidad de trabajo vive en su worktree; el árbol principal solo integra y verifica.
- Una rama por worktree, con la sesión movida dentro antes de editar. Un solo escritor por worktree;
  los subagentes en paralelo solo leen.
- Al integrar: `fetch`, rebase sobre `origin/main`, verificación, merge fast-forward, publicar y retirar
  worktree y rama.

## Gate de verificación

- Gate rápido, obligatorio en cada unidad:
  `PYTHONPATH=src python -m unittest discover -s tests`
- Un gate fallido bloquea la integración y la publicación. Sin `--no-verify`, sin saltar hooks y sin
  integrar «para arreglar después».
- No hay CI propia todavía: si se añade, el run verde sobre la rama de integración pasa a ser parte
  del gate.
- No hay E2E: es un CLI. No añadir Playwright ni navegadores a este repositorio.

## Datos y privacidad

- No commitear `.env`, credenciales, perfiles reales, `jobs.db` ni rutas personales.
- El repositorio es público: los ejemplos y fixtures deben ser sintéticos.

## Cierre

- Registrar comandos y resultados reales en el handoff del hub cuando el trabajo provenga de un slug.
- Actualizar el `README.md` si cambia el contrato de entrada, el flujo o los comandos.

## Puertas de aprobación

- Publicar, cambiar visibilidad o reescribir historial requiere aprobación explícita en el momento.
