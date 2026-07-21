# Cómo obtener el ID de tu canal de YouTube (para `/social media add`)

El comando `/social media add` funciona mejor si le das el **ID real del canal**
(`UC...`) en vez de tu `@handle` o el link normal — el ID no cambia nunca, aunque
cambies el nombre o el @handle de tu canal más adelante, y evita que el bot tenga
que "adivinar" cuál es tu canal.

## Paso a paso

1. Entra a tu canal de YouTube desde un navegador normal (computadora, no celular).
2. Haz clic derecho en cualquier parte vacía de la página → **"Ver código fuente de
   la página"** (o presiona `Ctrl + U` / `Cmd + U` en Mac).
3. Se abre una pestaña nueva con todo el código HTML de la página. Busca con
   `Ctrl + F` (o `Cmd + F`) la palabra **`rss+xml`**.
4. Vas a encontrar una línea parecida a esta:

   ```html
   <link rel="alternate" type="application/rss+xml" title="RSS"
         href="https://www.youtube.com/feeds/videos.xml?channel_id=UCTUbSlnDQa-a8Z5uL5HQgRw">
   ```

5. Tu ID es la parte que empieza con `UC` y viene después de `channel_id=`:

   ```
   UCTUbSlnDQa-a8Z5uL5HQgRw
   ```

   Cópialo completo (24 caracteres: `UC` + 22 más).

## Verifica que es el correcto (opcional, pero recomendado)

Pega esta URL en tu navegador, reemplazando el ID por el tuyo:

```
https://www.youtube.com/feeds/videos.xml?channel_id=TU_ID_AQUI
```

Si te aparece el nombre de tu canal en un `<title>` y tus videos más recientes en
bloques `<entry>`, el ID es correcto.

## Úsalo en Discord

```
/social media add plataforma:YouTube canal:UCTUbSlnDQa-a8Z5uL5HQgRw
```

Cuando el bot confirme, debe mostrarte el **nombre real de tu canal** en la
respuesta — si en cambio ves el mismo ID repetido como nombre, algo salió mal y
hay que revisar el ID de nuevo.

## Alternativa más rápida (si tu canal ya tiene @handle)

Muchas veces el bot puede resolver el canal directo desde el `@handle`, sin que
tengas que hacer nada de esto:

```
/social media add plataforma:YouTube canal:@Lial_97
```

El método del código fuente (arriba) es el respaldo para cuando eso no funciona,
o si prefieres tener el ID exacto de una vez y no depender de la resolución
automática.
