# Guía Reutilizable de Skills y Procedimiento de Diseño UI (Anti-AI-Slop)

Este documento resume las **skills**, herramientas de auditoría automática y el **procedimiento paso a paso** aplicados para eliminar patrones genéricos (*AI slop*), estandarizar la interfaz de usuario, añadir micro-animaciones con propósito e incorporar iconos vectoriales consistentes. Puede reutilizarse directamente en futuros proyectos web o paneles administrativos.

---

## 1. Catálogo de Skills Utilizadas

### 1.1 `design-taste-frontend` (`tasteskill v2`)
- **Ubicación en el proyecto:** `.agents/skills/design-taste-frontend/`
- **Para qué sirve:** Define dirección visual no genérica y audita resultados reales en código y navegador. Diferencia estrictamente entre **páginas editoriales/marketing** (`SKILL.md`) y **pantallas de aplicación/dashboards** (`references/app-screens.md`).
- **Referencias clave leídas y aplicadas:**
  - `references/app-screens.md`: reglas de arquitectura de paneles de trabajo (*Framed Sheet*, tira única de KPIs dividida por líneas, tablas sin rayado cebra, bordes de `1px` sutiles, contraste mínimo `4.5:1`, tipografía legible `>= 11–12px`, sin iconos metidos en círculos pastel).
  - `references/motion.md`: curvas de aceleración/desaceleración (`cubic-bezier(0.16, 1, 0.3, 1)` para entradas y `cubic-bezier(0.55, 0.055, 0.675, 0.19)` para salidas más rápidas), presupuestos de duración (`120ms`–`280ms` en UI operativa) y soporte obligatorio de `prefers-reduced-motion`.
- **Scripts de verificación incluidos:**
  - `scripts/draw.mjs --app`: sortea estilos destilados de productos reales (ej. `framed-sheet`, `achromatic-ledger`, `data-terminal`) manteniendo tokens de marca (`--keep palette`).
  - `scripts/lint.mjs --app`: analiza el código fuente para detectar uso de emojis/glifo Unicode en UI, acentos cliché (`indigo`/`violet`), abuso de fuentes monoespaciadas, `backdrop-blur`, sombras en tarjetas estáticas y `transition-all`.
  - `scripts/inspect.mjs --app`: abre la URL real en navegador headless a `1440px`, `768px` y `390px`, toma capturas (`desktop-fold.jpg`, `mobile-fold.jpg`) y mide alturas desalineadas (`ragged-row`), textos pegados al borde (`edge-text`), contraste real y tamaños de fuente.

### 1.2 `impeccable`
- **Ubicación en el proyecto:** `.agents/skills/impeccable/`
- **Para qué sirve:** Auditoría técnica de calidad y refinamiento en modo aplicativo (`Operate`).
- **Comandos y referencias clave:**
  - `.agents/skills/impeccable/scripts/impeccable.cmd context --target <ruta>`: inspecciona el contexto y tokens existentes del proyecto.
  - `.agents/skills/impeccable/scripts/impeccable.cmd detect --json <archivos>`: escanea antipatrones específicos (como fuentes sobreutilizadas tipo *Plus Jakarta Sans* / *Inter* sin personalidad, o bordes laterales gruesos `border-left: 3px` típicos de plantillas generadas).
  - `reference/operate.md`: consistencia de controles, densidad, estados vacíos/carga/error y coherencia de navegación.
  - `reference/clarify.md`: auditoría de textos de interfaz (*UX copy*) para hablar el lenguaje del usuario final y no el de la implementación interna.
  - `reference/craft-floor.md`: piso mínimo de accesibilidad, foco por teclado (`:focus-visible`), scrollbars, selección de texto y ausencia de decoración gratuita.
  - `reference/animate.md` y `reference/delight.md`: movimiento funcional para explicar estado, relación espacial y retroalimentación táctil sin animaciones gratuitas o bloqueantes.

### 1.3 `frontend-design`
- **Ubicación en el proyecto:** `.agents/skills/frontend-design/`
- **Para qué sirve:** Planificación intencional de paleta, tipografía y redacción de interfaz (evitar clichés visuales como tarjetas idénticas con sombra gris, encabezados con etiquetas *eyebrow* en mayúsculas y textos centrados genéricos).

### 1.4 `no-ai-slop`
- **Ubicación en el proyecto:** `~/.gemini/config/skills/no-ai-slop/`
- **Para qué sirve:** Depuración de redacción humana: voz activa, verbos concretos en botones (*Guardar evaluación*, *Importar ficha*), eliminación de jerga técnica en etiquetas de usuario y eliminación de guiones largos decorativos (`—`) o relleno vacío.

---

## 2. Procedimiento Paso a Paso para Reutilizar en Otros Proyectos

### Fase 1: Diagnóstico y Selección de Dirección Visual
1. Cargar el contexto de `impeccable`:
   ```powershell
   .agents/skills/impeccable/scripts/impeccable.cmd context --target src/frontend/index.html
   ```
2. Escanear el código existente en busca de antipatrones antes de editar:
   ```powershell
   .agents/skills/impeccable/scripts/impeccable.cmd detect --json src/frontend/index.html src/frontend/css/style.css
   node .agents/skills/design-taste-frontend/scripts/lint.mjs --app src/frontend/
   ```
3. Inspeccionar la app en vivo para obtener línea base de medidas y capturas en escritorio, tablet y móvil:
   ```powershell
   node .agents/skills/design-taste-frontend/scripts/inspect.mjs --app http://127.0.0.1:8000/ --out .taste-skill/inspect-before
   ```
4. Elegir un estilo estructural acorde al dominio (para sistemas de auditoría, administración o consolas B2B, usar `--app` con estilos como `framed-sheet` o `achromatic-ledger`):
   ```powershell
   node .agents/skills/design-taste-frontend/scripts/draw.mjs --app --kind support --brief "<descripción del producto>" --screens list,detail,settings --theme light --keep palette --options 3
   node .agents/skills/design-taste-frontend/scripts/draw.mjs --app --kind support --brief "<descripción>" --screens list,detail,settings --theme light --keep palette --style framed-sheet
   ```

### Fase 2: Estándares Visuales y Limpieza de Tokens
1. **Tipografía (máximo 2 familias):** usar una fuente editorial/corporativa clara (ej. `IBM Plex Sans`) para toda la interfaz y reservar la monoespaciada (`IBM Plex Mono`) únicamente para identificadores, códigos, URLs o bloques de código/SQL. Mantener `html { font-size: 16px; }` para que las escalas `rem` no compriman el texto por debajo de `11px`–`12px`.
2. **Librería de iconos vectoriales única:** reemplazar todo símbolo Unicode (`✕`, `☰`, `✓`, `○`, `▲`, `▼`, `→`) por una única familia SVG con trazo consistente (en este proyecto: **Lucide Icons v0.460.0** empaquetado localmente en `src/frontend/js/lucide.min.js` + wrapper React `<Icon />`).
3. **Jerarquía sin ruido visual:**
   - Agrupar métricas KPI en una sola tira dividida por líneas de `1px` (`.kpi-strip`) en lugar de cajas flotantes con colores pastel distintos.
   - Usar bordes sutiles de `1px` en contenedores, eliminar `border-left` decorativos gruesos, evitar `backdrop-blur` y reservar sombras solo para elementos superpuestos (modales, *drawers* y notificaciones *toast*).
   - Garantizar márgenes laterales de al menos `16px`–`20px` en barras laterales y `24px` en el lienzo principal.

### Fase 3: Depuración de Lenguaje (*Anti-AI-Slop UX Copy*)
1. Auditar cada etiqueta de navegación, botón, filtro y pestaña preguntándose: *¿Un usuario de negocio o auditor entiende qué hace esto sin conocer el código interno?*
   - **Antes (jerga técnica):** `UNSA • PIMS Agente 6`, `SQL • ISO`, `Nueva Medida 10.2`, `Importar D34`, `Usuario en sesión (Mock)`, `Cl. 9.3`.
   - **Después (lenguaje del dominio):** `Gestión de Privacidad`, `Consultor de auditoría`, `Nueva medida correctiva`, `Importar formato (.docx)`, `Auditor en sesión`.
2. Estandarizar altura y jerarquía de acciones: máximo 1–2 acciones principales en cabecera; los documentos secundarios se agrupan en barras o tarjetas dedicadas.

### Fase 4: Movimiento Funcional y Mejora de Contenedores Complejos
1. **Curvas y duraciones (`animate.md` + `motion.md`):**
   - Paneles laterales (*drawers*): mantener montados en el DOM para animar entrada (`280ms cubic-bezier(0.16, 1, 0.3, 1)`) y salida más veloz (`180ms cubic-bezier(0.55, 0.055, 0.675, 0.19)`), más cierre con tecla `Esc`.
   - Modales y cambios de pestaña: entrada sutil (`180–220ms`, desplazamiento máximo `4–8px`), retroalimentación de clic en botones (`translateY(1px)` en `120ms`) y acordeones fluidos mediante `grid-template-rows: 0fr -> 1fr`.
   - Incluir `@media (prefers-reduced-motion: reduce)` en CSS.
2. **Tablas Markdown y paneles conversacionales:**
   - Envolver tablas generadas por Markdown en contenedores `.chat-table-scroll` (`overflow-x: auto`) y permitir que la burbuja escale con el ancho del panel (`max-w-[97%] min-w-0`), evitando desbordamientos horizontales.
   - Incorporar **redimensionamiento interactivo por arrastre** + botón de expansión de ancho, botones de **copia al portapapeles** y **acciones rápidas contextuales** (enlaces directos a expedientes detectados, descargas `.docx` y navegación a módulos).

### Fase 5: Validación Final y Limpieza
1. Volver a ejecutar `impeccable detect --json`, `lint.mjs --app` e `inspect.mjs --app`, exigiendo **`0 FAIL`**.
2. Abrir y revisar visualmente las capturas finales (`desktop-fold.jpg`, `mobile-fold.jpg`) para verificar alineación, contraste y legibilidad de tablas o tarjetas.
3. Ejecutar pruebas unitarias/E2E (`pytest`, Playwright) sobre la aplicación en ejecución y eliminar la carpeta temporal `.taste-skill/` antes de hacer commit.
