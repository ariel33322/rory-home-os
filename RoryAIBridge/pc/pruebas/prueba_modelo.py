"""A quién llama la persona con @. La misma lista se comprueba en el teléfono (Textos.para)."""
import sys, unittest; from pathlib import Path; sys.path.insert(0, str(Path(__file__).parents[1])); import modelo
C = {'claude': ['@claude mira lo de codex', '@Claude: hola', 'oye @CLAUDE.', '(@claude)', 'hola\n@claude', '@claude, escribe a x@codex.com'],
     'codex': ['@CODEX, revisa', '@codex corrige', '@codex y `@claude`', '@codex\n```\n@claude\n```', '@codex\n> @claude dijo', '@codex mira «@claude hazlo»', '¿@codex?'],
     'rory': ['@rory abre dolphin', 'oye @Rory, ¿qué opinas?'], 'claude rory': ['@claude revisa y @rory pon música'],
     'antigravity': ['@antigravity crea el PDF', '/@Antigravity!'],
     'codex claude': ['@codex programa y @claude revisa', '@codex a @claude b @codex c', '@codex,@claude'], 'claude codex': ['@claude y luego @codex'],
     '': ['', 'hola', 'Claude, ¿qué opinas?', '¿Qué opinan de la propuesta de Claude?', '@todos ¿qué opinan?', '@codex y @todos', 'Usuario@claude.ai', 'x@codex', '@claude.com', '@claudette', '@codex_1', '@claude-x', '`@codex`', '```\n@codex', '> @codex']}
class P(unittest.TestCase):
    def test_para(self):
        for q, l in C.items():
            for t in l: self.assertEqual(' '.join(modelo.para(t)), q, t)
if __name__ == '__main__': unittest.main()
