import asyncio
import random
import re
from urllib.parse import urljoin
from playwright.async_api import async_playwright

try:
    from playwright_stealth import stealth_async
except ImportError:
    stealth_async = None

# 🌍 PREFIXOS PERMITIDOS E ORDEM DE PRIORIDADE
# Prioriza países com menor rotatividade/VoIP antes de tentar EUA (+1)
PREFIXOS_PRIORITARIOS = ("+358", "+351", "+44", "+33", "+49", "+31")
PREFIXOS_ACEITOS = ("+358", "+351", "+44", "+33", "+49", "+31", "+1")

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
]

FONTES_SMS = [
    {"nome": "Quackr PT P1", "url": "https://quackr.io/pt/temporary-numbers", "tipo": "quackr"},
    {"nome": "Quackr Global", "url": "https://quackr.io/temporary-numbers", "tipo": "quackr"},
    {"nome": "SMS-Man Gratis PT", "url": "https://sms-man.com/pt/free-numbers", "tipo": "smsman"},
    {"nome": "SMS-Man Gratis EN", "url": "https://sms-man.com/free-numbers", "tipo": "smsman"},
    {"nome": "Receive-SMSS", "url": "https://receive-smss.com/", "tipo": "padrao"},
    {"nome": "SMSToMe", "url": "https://smstome.com/country/usa", "tipo": "padrao"},
    {"nome": "AnonymSMS", "url": "https://anonymsms.com/", "tipo": "padrao"},
    {"nome": "TempSMSS", "url": "https://tempsmss.com/", "tipo": "padrao"},
    {"nome": "SMS24", "url": "https://sms24.me/en/countries/us", "tipo": "padrao"},
    {"nome": "OnlineSMS", "url": "https://online-sms.org/", "tipo": "padrao"},
    {"nome": "Receive-SMS.cc", "url": "https://receive-sms.cc/", "tipo": "padrao"},
    {"nome": "SMS-Online.co", "url": "https://sms-online.co/", "tipo": "padrao"},
    {"nome": "Receive-SMS.com", "url": "https://receive-sms.com/", "tipo": "padrao"},
    {"nome": "FreePhoneNum", "url": "https://freephonenum.com/", "tipo": "padrao"},
    {"nome": "Sellaite SMS", "url": "https://sms.sellaite.com/", "tipo": "padrao"},
    {"nome": "ReceiveSMS.co", "url": "https://receivesms.co/", "tipo": "padrao"},
    {"nome": "MyTempSMS", "url": "https://mytempsms.com/", "tipo": "padrao"},
    {"nome": "7SIM", "url": "https://7sim.net/", "tipo": "padrao"},
]


def extrair_numero_inteligente(texto, href=""):
    """
    Identifica o número de telefone no texto do card ou na URL do link.
    """
    combinado = f"{texto or ''} {href or ''}"
    num_texto = re.findall(r"\+\d{10,15}", combinado)
    for num in num_texto:
        if any(num.startswith(p) for p in PREFIXOS_ACEITOS):
            return num

    for alvo in [texto or "", href or ""]:
        digitos_encontrados = re.findall(r"\b\d{10,15}\b", alvo)
        for dig in digitos_encontrados:
            texto_lc = alvo.lower()
            if any(k in texto_lc for k in ["finland", "finlandia"]):
                cand = "+358" + dig if not dig.startswith("358") else "+" + dig
            elif any(k in texto_lc for k in ["portugal", "pt"]):
                cand = "+351" + dig if not dig.startswith("351") else "+" + dig
            elif any(k in texto_lc for k in ["uk", "united-kingdom", "england"]):
                cand = "+44" + dig if not dig.startswith("44") else "+" + dig
            elif any(k in texto_lc for k in ["france", "francia", "fr"]):
                cand = "+33" + dig if not dig.startswith("33") else "+" + dig
            elif any(k in texto_lc for k in ["germany", "alemanha", "de"]):
                cand = "+49" + dig if not dig.startswith("49") else "+" + dig
            elif any(k in texto_lc for k in ["usa", "us", "america", "united-states"]):
                cand = "+1" + dig if not dig.startswith("1") else "+" + dig
            else:
                cand = "+" + dig

            if any(cand.startswith(p) for p in PREFIXOS_ACEITOS) and 11 <= len(cand) <= 16:
                return cand

    return None


def analisar_recencia_estrita(texto):
    """
    Exige comprovação explícita de recência (< 2h) e rejeita marcas antigas ou textos de menu.
    """
    texto_limpo = re.sub(r"\s+", " ", texto or "").strip()
    texto_lc = texto_limpo.lower()

    if any(
        t in texto_lc
        for t in [
            "year ago",
            "years ago",
            "month ago",
            "months ago",
            "week ago",
            "weeks ago",
            "day ago",
            "days ago",
            "dias atrás",
            "semanas atrás",
            "meses atrás",
            "anos atrás",
        ]
    ):
        return False, "❌ DESCARTE: Carimbo antigo detectado", 0, ""

    for m in re.finditer(r"\b(\d{1,3})\s*(?:hour|hours|hora|horas|h)\s*(?:ago|atrás)\b", texto_lc):
        if int(m.group(1)) > 2:
            return False, f"🔴 ANTIGO (Há {m.group(1)}h)", 0, ""

    m_hora_exata = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?\b", texto_lc)
    hora_str = m_hora_exata.group(0) if m_hora_exata else ""

    match_min = re.search(r"\b(\d{1,3})\s*(?:min|mins|minute|minutes|minutos|m)\s*(?:ago|atrás)\b", texto_lc)
    if match_min:
        mins = int(match_min.group(1))
        if mins <= 120:
            detalhe = f" | Hora ref: {hora_str}" if hora_str else ""
            return True, f"🟢 FRESH (Há {mins} min{detalhe})", 90 - mins, hora_str
        return False, f"🔴 ANTIGO (Há {mins} min)", 0, hora_str

    match_hour = re.search(r"\b(\d{1,2})\s*(?:hour|hours|hora|horas|h)\s*(?:ago|atrás)\b", texto_lc)
    if match_hour:
        horas = int(match_hour.group(1))
        if horas <= 2:
            detalhe = f" | Hora ref: {hora_str}" if hora_str else ""
            return True, f"🟡 RECENTE (Há {horas}h{detalhe})", 60 - (horas * 10), hora_str
        return False, f"🔴 DESPOSICIONADO (Há {horas}h)", 0, hora_str

    if any(term in texto_lc for term in ["just now", "agora mesmo", "added now", "new number"]):
        detalhe = f" ({hora_str})" if hora_str else ""
        return True, f"🔥 ULTRA FRESH (Agora{detalhe})", 100, hora_str

    if hora_str and any(k in texto_lc for k in ["today", "hoje", "added", "online", "active"]):
        return True, f"🟡 RECENTE (Horário: {hora_str})", 55, hora_str

    return False, "❌ DESCARTE: Sem indicador exato de tempo recente", 0, hora_str


def tem_mensagem_antiga_na_caixa(texto_lc):
    """
    Verifica se dentro da caixa de SMS existem mensagens de horas (> 2h), dias, semanas, meses ou anos.
    """
    if any(
        t in texto_lc
        for t in [
            "year ago",
            "years ago",
            "month ago",
            "months ago",
            "week ago",
            "weeks ago",
            "day ago",
            "days ago",
            "dias atrás",
            "semanas atrás",
            "meses atrás",
            "anos atrás",
        ]
    ):
        return True, "Mensagens de dias/semanas/meses na caixa"

    for m in re.finditer(r"\b(\d{1,3})\s*(?:hour|hours|hora|horas|h)\s*(?:ago|atrás)\b", texto_lc):
        if int(m.group(1)) > 2:
            return True, f"Mensagem de {m.group(1)}h atrás na caixa"

    return False, ""


async def aguardar_desafio_cloudflare(page, max_espera_seg=12):
    for _ in range(max_espera_seg):
        try:
            titulo = (await page.title() or "").lower()
            corpo = (
                await page.evaluate(
                    "() => (document.body && document.body.innerText) ? document.body.innerText.slice(0, 1200).toLowerCase() : ''"
                )
                or ""
            )
            bloqueio = any(
                marcador in titulo or marcador in corpo
                for marcador in [
                    "just a moment",
                    "um momento",
                    "checking your browser",
                    "verifying you are human",
                    "attention required",
                    "ddos-guard",
                    "cf-browser-verification",
                ]
            )
            if not bloqueio:
                return True
        except Exception:
            pass
        await asyncio.sleep(1)
    return False


async def configurar_contexto_anti_cloudflare(browser):
    ua = random.choice(USER_AGENTS)
    context = await browser.new_context(
        user_agent=ua,
        viewport={"width": 1366, "height": 768},
        locale="en-US",
        extra_http_headers={
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8,pt;q=0.7",
            "Upgrade-Insecure-Requests": "1",
            "DNT": "1",
        },
    )

    async def _filtrar_rotas(route):
        req = route.request
        url_lc = req.url.lower()
        tipo_rec = req.resource_type
        if tipo_rec in ("image", "media", "font") or any(
            ext in url_lc
            for ext in [".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".mp4", ".mp3", ".woff", ".woff2", ".ttf", ".otf"]
        ):
            await route.abort()
            return
        await route.continue_()

    await context.route("**/*", _filtrar_rotas)
    return context


async def _preparar_pagina(context):
    page = await context.new_page()
    if stealth_async:
        try:
            await stealth_async(page)
        except Exception:
            pass
    return page


async def processar_fonte(fonte, browser, semaphore):
    async with semaphore:
        context = await configurar_contexto_anti_cloudflare(browser)
        page = await _preparar_pagina(context)
        numeros_encontrados = []

        try:
            await page.goto(fonte["url"], timeout=35000, wait_until="domcontentloaded")
            await aguardar_desafio_cloudflare(page, max_espera_seg=10)
            await page.wait_for_timeout(1800)

            elementos_dom = await page.evaluate(
                """() => {
                    const seletores = 'a, .number-card, .card, tr, .col-md-4, .col-sm-6, .col-12, .free-number-card, [class*="number"], li, div';
                    const itens = [];
                    const vistos = new Set();
                    document.querySelectorAll(seletores).forEach(el => {
                        const a = el.tagName === 'A' ? el : el.querySelector('a');
                        const href = a ? (a.getAttribute('href') || '') : '';
                        const text = (el.innerText || el.textContent || '').trim();
                        if (text && text.length > 3 && text.length < 450) {
                            const chave = href + '|' + text.slice(0, 120);
                            if (!vistos.has(chave)) {
                                vistos.add(chave);
                                itens.push({ href: href.trim(), text });
                            }
                        }
                    });
                    return itens;
                }"""
            )

            base_url_limpa = fonte["url"].rstrip("/")

            for item in elementos_dom:
                href = item["href"]
                text = item["text"]
                num_valido = extrair_numero_inteligente(text, href)

                if num_valido and href and href not in ["#", "/", ""]:
                    link_direto = urljoin(fonte["url"], href)
                    if link_direto.rstrip("/") == base_url_limpa:
                        continue

                    eh_recente, status_tempo, score, hora_ref = analisar_recencia_estrita(text)

                    if eh_recente and not any(n["numero"] == num_valido for n in numeros_encontrados):
                        numeros_encontrados.append(
                            {
                                "numero": num_valido,
                                "link": link_direto,
                                "fonte": fonte["nome"],
                                "status_tempo": status_tempo,
                                "hora_ref": hora_ref,
                                "score": score,
                            }
                        )
        except Exception:
            print(f"  ├─ ⚠️ {fonte['nome']}: Timeout/Bloqueio na leitura inicial")
        finally:
            await context.close()

        print(f"  ├─ {fonte['nome']}: {len(numeros_encontrados)} número(s) comprovadamente recentes")
        return numeros_encontrados


async def _coletar_conteudo_com_paginacao(page, max_paginas=4):
    """
    Lê a página atual da caixa de SMS e avança por links/botões de paginação
    para inspecionar mensagens mais antigas também.
    """
    textos_acumulados = []
    urls_visitadas = set()
    total_tamanho = 0
    total_linhas = 0

    for _ in range(max_paginas):
        url_atual = page.url or ""
        if url_atual and url_atual in urls_visitadas:
            break
        if url_atual:
            urls_visitadas.add(url_atual)

        resultado = await page.evaluate(
            """() => {
                const elems = document.querySelectorAll('table, .messages, .sms-list, .messages-list, .chat-box, main, body');
                let texto = '';
                let linhasSms = 0;
                elems.forEach(el => { texto += ' ' + (el.innerText || ''); });
                document.querySelectorAll('tr, .message, .sms-item, .msg').forEach(row => {
                    const t = (row.innerText || '').trim();
                    if (t.length > 8) linhasSms += 1;
                });
                return { texto: texto, tamanho: texto.length, linhasSms: linhasSms };
            }"""
        )

        texto_pag = resultado.get("texto") or ""
        if texto_pag:
            textos_acumulados.append(texto_pag)
        total_tamanho += resultado.get("tamanho") or 0
        total_linhas += resultado.get("linhasSms") or 0

        # Se já encontrou mensagem antiga, não precisa avançar mais páginas
        if tem_mensagem_antiga_na_caixa(texto_pag.lower())[0]:
            break

        # Procura próximo link ou botão de paginação
        prox_info = await page.evaluate(
            """() => {
                const candidatos = Array.from(document.querySelectorAll('.pagination a, .pagination button, nav a, a, button'));
                for (const el of candidatos) {
                    const txt = (el.innerText || el.textContent || '').trim().toLowerCase();
                    const aria = (el.getAttribute('aria-label') || '').toLowerCase();
                    const href = (el.getAttribute('href') || '').trim();
                    if (
                        txt === '»' || txt === 'next' || txt === 'próximo' || txt === '>' ||
                        aria.includes('next') || /^(2|3|4)$/.test(txt)
                    ) {
                        const cls = (el.className || '').toLowerCase();
                        const ativo = cls.includes('active') || cls.includes('current') || el.getAttribute('aria-current') === 'page';
                        if (!ativo) {
                            return { href, txt };
                        }
                    }
                }
                return null;
            }"""
        )

        if not prox_info:
            break

        href_prox = prox_info.get("href") or ""
        try:
            if href_prox and not href_prox.startswith("#") and not href_prox.lower().startswith("javascript:"):
                alvo_url = urljoin(page.url, href_prox)
                if alvo_url in urls_visitadas:
                    break
                await page.goto(alvo_url, timeout=20000, wait_until="domcontentloaded")
                await aguardar_desafio_cloudflare(page, max_espera_seg=6)
                await page.wait_for_timeout(1200)
            else:
                btn = page.locator(".pagination a, .pagination button, nav a, a, button").filter(
                    has_text=re.compile(r"^(»|next|próximo|>|2|3|4)$", re.I)
                ).first
                if await btn.count() > 0:
                    await btn.click(timeout=5000)
                    await page.wait_for_timeout(1200)
                else:
                    break
        except Exception:
            break

    return {
        "texto": "\n".join(textos_acumulados),
        "tamanho": total_tamanho,
        "linhasSms": total_linhas,
    }


async def analisar_caixa_sms_completa(item, browser, semaphore):
    async with semaphore:
        context = await configurar_contexto_anti_cloudflare(browser)
        page = await _preparar_pagina(context)

        item["fossil"] = False
        item["ja_usado_suspeito"] = False
        item["motivo_descarte"] = ""
        item["usos_youtube"] = 0
        item["usos_google"] = 0
        item["leitura_ok"] = False

        try:
            await page.goto(item["link"], timeout=28000, wait_until="domcontentloaded")
            await aguardar_desafio_cloudflare(page, max_espera_seg=8)
            await page.wait_for_timeout(1500)

            resultado = await _coletar_conteudo_com_paginacao(page, max_paginas=4)

            conteudo_lc = (resultado["texto"] or "").lower()
            item["leitura_ok"] = resultado["tamanho"] > 50

            bloqueio_conteudo = any(
                b in conteudo_lc
                for b in [
                    "unlock received sms content",
                    "view a short ad",
                    "take action to continue accessing",
                    "unlock messages",
                    "code after a short form",
                ]
            )

            padroes_yt = [
                r"\bg-\d{5,6}\b",
                r"\byoutube\b",
                r"\byt code\b",
                r"\byt-verification\b",
            ]
            padroes_google = [
                r"\bg-\d{5,6}\b",
                r"\bgoogle\b",
                r"\bgmail\b",
                r"\bg-account\b",
                r"\bgoogle verification\b",
                r"\bcódigo de verificação\b",
                r"\bverification code\b",
            ]

            item["usos_youtube"] = sum(len(re.findall(p, conteudo_lc, re.IGNORECASE)) for p in padroes_yt)
            item["usos_google"] = sum(len(re.findall(p, conteudo_lc, re.IGNORECASE)) for p in padroes_google)

            msg_antiga, motivo_antigo = tem_mensagem_antiga_na_caixa(conteudo_lc)
            item["fossil"] = msg_antiga

            sinais_reuso = [
                "already used",
                "too many requests",
                "limit reached",
                "number has been used",
                "invalid phone number",
                "já foi usado",
                "limite atingido",
                "security code",
                "verification",
            ]
            codigos_otp_encontrados = len(re.findall(r"\b(?:g-\d{5,6}|\d{4,8})\b", conteudo_lc))

            if bloqueio_conteudo:
                item["ja_usado_suspeito"] = True
                item["motivo_descarte"] = "Caixa bloqueada por anúncio/formulário"
            elif msg_antiga:
                item["ja_usado_suspeito"] = True
                item["motivo_descarte"] = motivo_antigo
            elif any(s in conteudo_lc for s in sinais_reuso) or resultado.get("linhasSms", 0) >= 8 or codigos_otp_encontrados >= 4:
                item["ja_usado_suspeito"] = True
                item["motivo_descarte"] = "Histórico de mensagens/códigos na caixa"

        except Exception:
            item["usos_youtube"] = 999
            item["usos_google"] = 999
            item["leitura_ok"] = False
            item["motivo_descarte"] = "Falha ao abrir caixa SMS"
        finally:
            await context.close()

        return item


def ordenar_por_prioridade(lista):
    def peso(item):
        num = item["numero"]
        prio = 99
        for idx, prefixo in enumerate(PREFIXOS_PRIORITARIOS):
            if num.startswith(prefixo):
                prio = idx
                break
        return (prio, -item.get("score", 0))

    return sorted(lista, key=peso)


def exibir_relatorio(analisados, total_coletados):
    print("\n" + "=" * 70)
    print("🚀 RELATÓRIO FINAL: NÚMEROS FILTRADOS POR RECÊNCIA E REUSO")
    print("=" * 70)

    validos = [
        i
        for i in analisados
        if i.get("leitura_ok", False)
        and not i.get("fossil", False)
        and not i.get("ja_usado_suspeito", False)
    ]

    yt_aprovados = [i for i in validos if i.get("usos_youtube", 999) == 0]
    google_aprovados = [i for i in validos if i.get("usos_google", 999) == 0]

    yt_ordenados = ordenar_por_prioridade(yt_aprovados)
    google_ordenados = ordenar_por_prioridade(google_aprovados)

    print("\n🔴 [GRUPO 1: VERIFICAÇÃO DE CANAL YOUTUBE]")
    if yt_ordenados:
        for i, item in enumerate(yt_ordenados, 1):
            tag_eua = " ⚠️ [EUA - RISCO VOIP]" if item["numero"].startswith("+1") else " 🟢 [PRIORIDADE]"
            print(f"{i}. 📱 {item['numero']}{tag_eua}")
            print(f"   ⏱️ Comprovação: {item['status_tempo']}")
            print(f"   🌐 Fonte: {item['fonte']}")
            print(f"   🔗 Link Direto: {item['link']}")
            print("-" * 70)
    else:
        print("   ❌ Nenhum número recente/limpo verificado nesta execução.")

    print("\n🔵 [GRUPO 2: CRIAÇÃO DE CONTA GOOGLE / GMAIL]")
    if google_ordenados:
        for i, item in enumerate(google_ordenados, 1):
            tag_eua = " ⚠️ [EUA - RISCO VOIP]" if item["numero"].startswith("+1") else " 🟢 [PRIORIDADE]"
            print(f"{i}. 📱 {item['numero']}{tag_eua}")
            print(f"   ⏱️ Comprovação: {item['status_tempo']}")
            print(f"   🌐 Fonte: {item['fonte']}")
            print(f"   🔗 Link Direto: {item['link']}")
            print("-" * 70)
    else:
        print("   ❌ Nenhum número recente/limpo verificado nesta execução.")

    descartados_reuso = sum(1 for i in analisados if i.get("ja_usado_suspeito") or i.get("fossil"))
    print("\n📊 Estatísticas da Varredura:")
    print(f"   • Candidatos extraídos: {total_coletados}")
    print(f"   • Descartados por bloqueio/histórico/reuso: {descartados_reuso}")
    print(f"   • Validados (< 2h e sem histórico): {len(validos)}")


async def main():
    print("\n⚡ [BOT SMS VERIFICATION v24 - PAGINATION SCAN + ANTI-REUSE GUARD] Iniciando...")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )

        semaphore_coleta = asyncio.Semaphore(5)
        semaphore_analise = asyncio.Semaphore(6)

        print("\n🌐 Fase 1: Coletando números com carimbo de tempo válido...")
        tasks_fontes = [processar_fonte(f, browser, semaphore_coleta) for f in FONTES_SMS]
        resultados = await asyncio.gather(*tasks_fontes)

        todos_candidatos = []
        for lista in resultados:
            for item in lista:
                if not any(c["numero"] == item["numero"] for c in todos_candidatos):
                    todos_candidatos.append(item)

        total_coletados = len(todos_candidatos)
        print(f"\n🔍 Fase 2: Analisando {total_coletados} números comprovadamente recentes...")

        if todos_candidatos:
            tasks_analise = [analisar_caixa_sms_completa(c, browser, semaphore_analise) for c in todos_candidatos]
            analisados = await asyncio.gather(*tasks_analise)
            exibir_relatorio(analisados, total_coletados)
        else:
            exibir_relatorio([], 0)

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
