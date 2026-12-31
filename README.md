# Rory Home OS

Sistema propio para el Echo Show 5 de 2.ª generación (Cronos), con la asistente de voz «Armidel».

Proyecto de **ariel33322**, desarrollado con la colaboración de tres asistentes de IA: **Claude** (Anthropic), **Codex** (OpenAI) y **Antigravity** (Google).

**Antes de instalar:** [funciones de la 0.3.4, preparación y solución de problemas para personas y asistentes de IA](AGENTS.md).
**Problemas y soluciones:** [qué falló, por qué, cómo se corrigió y qué puede fallar](docs/PROBLEMAS.md).
**Guía visual de uso:** [13 láminas con capturas reales del Echo y del panel web](docs/GUIA-VISUAL.md).
Proyecto comunitario experimental, no oficial. Compilar no modifica el Echo.

| Carpeta | Qué es |
|---|---|
| `rory-distro` | El sistema del Echo: pantalla, voz, música, YouTube, panel web, instalador y emulador |
| `rory-ai-gateway` | Pasarela de IA y avisos para una PC con Linux |
| `RoryAIBridge` | App Armidel para Android y su programa para la PC |

**No incluye** cuentas, claves de API, contraseñas, redes Wi-Fi, claves de firma, copias del equipo ni el núcleo y los controladores
de Amazon/MediaTek. Es código fuente: no hay una imagen lista para instalar.

## Compilar el sistema

Hace falta Linux x86_64 con clang, lld, llvm, make, patch, python3, openssl, curl, glib-compile-schemas y update-mime-database.
La primera vez descarga unos cientos de MB; todo queda dentro de la carpeta.

```sh
cd rory-distro
construir/clave-nueva.sh               # tu clave para firmar actualizaciones (solo una vez)
musica/compilar.sh                     # Spotify Connect (go-librespot)
navegador/compilar.sh                  # navegador para YouTube
construir/compilar.sh salida/a         # programas del Echo
python3 construir/imagen.py salida/a   # reúne todo en rory-os-VERSIÓN.tar.gz
```

Para actualizar por Wi-Fi un Echo que ya tenga Rory Home OS **con tu misma clave**: `instalar/por_red.py IP_DEL_ECHO`.

Antes de instalar por primera vez necesitas un Echo desbloqueado con TECHO5 y un respaldo completo. Un error puede dejarlo sin arrancar.
La ubicación inicial del clima está en `sistema/raiz/etc/rory/equipo.conf` y se puede cambiar en el Echo.

## Compilar la app

Con el SDK de Android (build-tools 36.1.0, plataforma 36) y JDK 17 o posterior: `RoryAIBridge/android/compilar.sh`.
La primera vez crea una clave de firma propia fuera del repositorio.

## Pasarela de IA

```sh
cd rory-ai-gateway
python3 -m venv .venv && .venv/bin/pip install -r requirements.lock
bin/rory-gateway clave guardar gemini  # la pide sin mostrarla y la guarda cifrada
```

En el Echo, la clave de la IA se escribe en su panel web y se queda en el aparato.

## Licencias

El código propio se publica bajo la [licencia MIT](LICENSE). No se cambia la licencia de recursos, grabaciones ni componentes de terceros: ver `rory-distro/licencias`,
`rory-distro/origen/assets/licenses` y `rory-distro/voz/local/pico/NOTICE`. ZXing (`RoryAIBridge/android/libs`) usa Apache 2.0.

**Excepción importante:** el modelo que reconoce «Armidel» se entrenó con datos no comerciales y no está bajo MIT.
Es para uso personal: [detalles](rory-distro/licencias/armidel-modelo.md).
