# Cómo agregar tu canal de YouTube a las alertas (`/social media add`)

## El método simple (recomendado para todos)

Solo necesitas **copiar el link de tu canal** desde la barra de direcciones de tu
navegador, y pegarlo en el comando:

```
/social media add plataforma:YouTube canal:https://www.youtube.com/@TuUsuario
```

El bot se encarga de todo lo técnico automáticamente: entra a esa página, encuentra
el identificador único de tu canal, y confirma que funciona — no necesitas hacer
nada más. Funciona igual si pegas cualquiera de estos:

- El link de tu canal con `@usuario`: `https://www.youtube.com/@TuUsuario`
- El link con `/channel/UC...`: `https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx`
- Solo tu `@usuario`, sin el link completo: `@TuUsuario`

**Cómo saber si funcionó:** el bot te va a responder con el **nombre real de tu
canal**. Si en cambio ves un texto largo que empieza con `UC...` como si fuera el
nombre, algo no se resolvió bien — probá con el método manual de abajo.

## Si el método simple no funciona: obtener el ID a mano

Esto es un respaldo, normalmente no hace falta:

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

   Cópialo completo (24 caracteres: `UC` + 22 más) y úsalo así:

   ```
   /social media add plataforma:YouTube canal:UCTUbSlnDQa-a8Z5uL5HQgRw
   ```

## Verifica el ID por tu cuenta (opcional)

Pega esta URL en tu navegador, reemplazando el ID por el tuyo:

```
https://www.youtube.com/feeds/videos.xml?channel_id=TU_ID_AQUI
```

Si te aparece el nombre de tu canal en un `<title>` y tus videos más recientes en
bloques `<entry>`, el ID es correcto.
