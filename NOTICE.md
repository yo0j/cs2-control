# Third-party components

CS2 Control не распространяет сторонние бинарники в этом репозитории.
Установщик скачивает их с официальных релизов и проверяет SHA256:

| Компонент | Версия | Источник | Лицензия (см. upstream) |
|---|---|---|---|
| Metamod:Source | 2.0.0-git1494 (dev) | github.com/alliedmodders/metamod-source | AlliedModders / GPL-совместимая |
| CounterStrikeSharp + MatchZy | MatchZy 0.9.3 (with CSSharp, Linux) | github.com/shobhit-pathak/MatchZy | MatchZy MIT; CSSharp — см. репозиторий |
| NadeLauncher | 1.0.3 | github.com/StefanKunde/NadeLauncher | см. репозиторий |
| SteamCMD / CS2 Dedicated Server | latest | Valve (Steam) | Valve SSA |
| Caddy | 2-alpine (Docker) | caddybuilds/caddy | Apache-2.0 |
| Django, Gunicorn, WhiteNoise, pyotp, segno | pip | PyPI | BSD/MIT/Apache-2.0 |

Перед публичным распространением бинарников или готовых образов проверьте
лицензии каждого компонента и приложите необходимые тексты/attribution.
