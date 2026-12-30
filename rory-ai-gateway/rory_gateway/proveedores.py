"""Adaptadores de las tres IA con sus SDK oficiales. Cada uno entrega trozos de texto y, al final, un Uso."""
import asyncio
from dataclasses import dataclass

CLAVE_DE = dict(gpt='openai', claude='anthropic', gemini='gemini')


@dataclass
class Uso:
    entrada: int = 0
    salida: int = 0


class ErrorIA(Exception):
    """tipo: sin_autorizacion sin_clave sin_modelo tope clave permiso saldo limite modelo peticion rechazo servidor red tiempo"""

    def __init__(self, tipo, mensaje, espera_s=None):
        super().__init__(mensaje)
        self.tipo, self.mensaje, self.espera_s = tipo, mensaje, espera_s


TEXTOS = dict(clave='La clave de API no es válida', permiso='La cuenta no tiene permiso para usar este modelo', saldo='La cuenta de API no tiene saldo o alcanzó su límite de gasto',
              limite='Se alcanzó el límite de uso de la API', modelo='Ese modelo no existe o no está disponible', peticion='El proveedor rechazó la petición',
              rechazo='La IA no quiso responder a eso', servidor='El proveedor tiene un problema temporal', red='Sin conexión con el proveedor', tiempo='El proveedor tardó demasiado')


def error(tipo, espera=None): return ErrorIA(tipo, TEXTOS[tipo], espera)


def por_codigo(http, detalle='', espera=None):
    d = detalle.lower()
    if any(x in d for x in ('insufficient_quota', 'credit balance', 'billing_hard_limit')):
        return error('saldo')
    tipo = {401: 'clave', 402: 'saldo', 403: 'permiso', 404: 'modelo', 408: 'tiempo', 429: 'limite'}.get(http, 'servidor' if http >= 500 else 'peticion')
    if http == 400 and 'api key not valid' in d:
        tipo = 'clave'
    return error(tipo, espera if tipo == 'limite' else None)


def _espera(r):
    try:
        return max(0, int(float(r.headers.get('retry-after'))))
    except (AttributeError, TypeError, ValueError):
        return None


class Simulado:
    """Respuesta de mentira, marcada como tal. No usa red ni claves."""

    async def transmitir(self, nombre, mensajes, **_):
        for p in f'[Simulación de {nombre}] Recibí: «{mensajes[-1][1][:200]}». Mensajes en esta conversación: {len(mensajes)}.'.split(' '):
            await asyncio.sleep(0)
            yield p + ' '
        yield Uso()


class GPT:
    def __init__(self, clave, base=None):
        import openai
        self.m = openai
        self.c = openai.AsyncOpenAI(api_key=clave, base_url=base or 'https://api.openai.com/v1', timeout=120)

    async def transmitir(self, nombre, mensajes, sistema, modelo, max_tokens, esfuerzo):
        o = self.m
        try:
            s = await self.c.responses.create(model=modelo, instructions=sistema or None, input=[dict(role=r, content=t) for r, t in mensajes],
                                              max_output_tokens=max_tokens, store=False, stream=True)
            async with s:
                async for e in s:
                    if e.type in ('response.output_text.delta', 'response.refusal.delta'):
                        yield e.delta
                    elif e.type in ('response.completed', 'response.incomplete'):
                        u = e.response.usage
                        yield Uso(u.input_tokens, u.output_tokens) if u else Uso()
                    elif e.type == 'response.failed':
                        x = e.response.error
                        raise por_codigo(429 if x and x.code == 'rate_limit_exceeded' else 500, (x.code or '') if x else '')
                    elif e.type == 'error':
                        raise por_codigo(500, str(e.code or ''))
        except o.APITimeoutError:
            raise error('tiempo') from None
        except o.APIConnectionError:
            raise error('red') from None
        except o.APIStatusError as e:
            raise por_codigo(e.status_code, f'{e.code} {e.message}', _espera(e.response)) from None
        except o.APIError as e:
            raise por_codigo(500, str(e.code or '')) from None
        finally:
            await self.c.close()


class Claude:
    def __init__(self, clave, base=None):
        import anthropic
        self.m = anthropic
        self.c = anthropic.AsyncAnthropic(api_key=clave, base_url=base or 'https://api.anthropic.com', timeout=120)

    async def transmitir(self, nombre, mensajes, sistema, modelo, max_tokens, esfuerzo):
        a, k = self.m, {}
        if sistema:
            k['system'] = sistema
        if esfuerzo:
            k['output_config'] = dict(effort=esfuerzo)
        if 'haiku' not in modelo:     # Haiku no admite el modelo de respaldo ante un rechazo
            k.update(fallbacks='default', betas=['server-side-fallback-2026-07-01'])
        try:
            async with self.c.beta.messages.stream(model=modelo, max_tokens=max_tokens, messages=[dict(role=r, content=t) for r, t in mensajes], **k) as s:
                async for t in s.text_stream:
                    yield t
                f = await s.get_final_message()
            yield Uso(f.usage.input_tokens, f.usage.output_tokens)
            if f.stop_reason == 'refusal':
                raise error('rechazo')
        except a.APITimeoutError:
            raise error('tiempo') from None
        except a.APIConnectionError:
            raise error('red') from None
        except a.APIStatusError as e:
            raise por_codigo(e.status_code if e.status_code >= 400 else 500, e.message, _espera(e.response)) from None
        finally:
            await self.c.close()


class Gemini:
    def __init__(self, clave, base=None):
        from google import genai
        from google.genai import errors, types
        self.e, self.t = errors, types
        self.c = genai.Client(api_key=clave, vertexai=False, http_options=types.HttpOptions(base_url=base or 'https://generativelanguage.googleapis.com/', timeout=120_000))

    async def transmitir(self, nombre, mensajes, sistema, modelo, max_tokens, esfuerzo):
        t, u, algo, fin = self.t, None, False, None
        cont = [t.Content(role='model' if r == 'assistant' else 'user', parts=[t.Part(text=x)]) for r, x in mensajes]
        try:
            async for p in await self.c.aio.models.generate_content_stream(model=modelo, contents=cont, config=t.GenerateContentConfig(system_instruction=sistema or None, max_output_tokens=max_tokens)):
                u = p.usage_metadata or u
                if p.candidates:
                    fin = p.candidates[0].finish_reason or fin
                if p.text:
                    algo = True
                    yield p.text
            yield Uso(u.prompt_token_count or 0, (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) if u else Uso()
            if not algo and fin != t.FinishReason.MAX_TOKENS:
                raise error('rechazo')
        except self.e.APIError as e:
            raise por_codigo(e.code or 500, str(e.message or ''), _espera(e.response)) from None
        except (TimeoutError, asyncio.TimeoutError):
            raise error('tiempo') from None
        except ErrorIA:
            raise
        except Exception as e:
            if type(e).__module__.split('.')[0] in ('httpx', 'httpx2', 'httpcore', 'httpcore2', 'aiohttp'):
                raise error('tiempo' if 'Timeout' in type(e).__name__ else 'red') from None
            raise
        finally:
            await self.c.aio.aclose()


REALES = dict(gpt=GPT, claude=Claude, gemini=Gemini)


def elegir(asistente, ajustes, claves):
    """Única puerta hacia las API de pago: sin autorización guardada no se crea ni el cliente."""
    cfg = ajustes.d['asistentes'][asistente]
    if cfg['modo'] == 'simulado':
        return Simulado()
    if ajustes.d['facturacion']['autorizada'] is not True:
        raise ErrorIA('sin_autorizacion', 'Las peticiones de pago no están autorizadas')
    if not cfg['modelo']:
        raise ErrorIA('sin_modelo', f'Falta elegir el modelo de {cfg["nombre"]}')
    clave = claves.leer(CLAVE_DE[asistente])
    if not clave:
        raise ErrorIA('sin_clave', f'Falta la clave de API de {cfg["nombre"]}')
    return REALES[asistente](clave)
