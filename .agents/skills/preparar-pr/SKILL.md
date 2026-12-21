---
name: preparar-pr
description: Lleva un cambio terminado a un pull request hacia main sin pisar el trabajo de los demás. Usar cuando el usuario pida subir, commitear o abrir un PR.
---

# Preparar el pull request

`main` se despliega solo en Render: nunca hacer commit ni push directo a `main`.

1. Revisar qué cambió y que no haya archivos privados:
   ```powershell
   git status --short
   git diff --stat
   ```
   Nunca agregar `.env`, `globex.db`, `cotizaciones_pdf/`, `CLAUDE.md`, documentos `.docx`/`.pdf` del equipo ni
   carpetas de bancos o entregables. Agregar los archivos por nombre, no con `git add .`.
2. Si todavía se está en `main`, crear la rama con el nombre de la persona y el tema:
   ```powershell
   git switch -c nombre/tema
   ```
3. Traer lo último de `main` y reubicar la rama encima:
   ```powershell
   git fetch origin
   git rebase origin/main
   ```
   Si hay conflictos en un archivo de otra área, no resolverlos a ciegas: avisar a la persona responsable.
4. Correr la skill `probar-cambios`.
5. Commit en español, en imperativo y sin coautorías de IA. Push de la rama y PR con `gh`:
   ```powershell
   git push -u origin nombre/tema
   gh pr create --base main --fill
   ```
   En la descripción: qué cambia para el cliente o el asesor, textos nuevos que necesitan aprobación, y qué
   pruebas se corrieron con su resultado.
6. No hacer merge: lo revisa la otra persona del equipo.
