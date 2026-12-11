(function () {
    "use strict";

    function hasClass(el, cls) {
        if (!el || typeof el.className !== "string") return false;
        return (" " + el.className + " ").indexOf(" " + cls + " ") !== -1;
    }

    function addClass(el, cls) {
        if (!el || hasClass(el, cls)) return;
        el.className = (el.className ? el.className + " " : "") + cls;
    }

    function removeClass(el, cls) {
        if (!el || typeof el.className !== "string") return;
        el.className = el.className
            .split(/\s+/)
            .filter(function (c) { return c && c !== cls; })
            .join(" ");
    }

    function safeHref(url) {
        if (typeof url !== "string" || !url) return "";
        if (url.charAt(0) === "/") return url;
        if (/^https?:\/\//i.test(url)) return url;
        return "";
    }

    function makeConversationId() {
        return "wc-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
    }

    $(function () {
        var wrapper = document.getElementById("chatbot-wrapper");
        var toggler = document.getElementById("chatbot-toggler");
        var container = document.getElementById("chatbot-container");
        var closeBtn = document.getElementById("close-chat");
        var settingsBtn = document.getElementById("chat-settings-btn");
        var toolbar = document.getElementById("chat-toolbar");
        var newBtn = document.getElementById("chat-new-btn");
        var expandBtn = document.getElementById("chat-expand-btn");
        var pageCtxSlot = document.getElementById("chat-page-ctx");
        var startersSlot = document.getElementById("chat-starters");
        var sendBtn = document.getElementById("send-btn");
        var input = document.getElementById("chat-input");
        var messages = document.getElementById("chat-messages");

        var cfgGet = (typeof mw !== "undefined" && mw && mw.config && typeof mw.config.get === "function")
            ? function (k) { return mw.config.get(k); }
            : function () { return undefined; };

        var graphFeatures = cfgGet("WikiChatbotGraphFeatures");
        var isEnhanced = Boolean(graphFeatures && typeof graphFeatures === "object" && graphFeatures.enabled);
        var initialPageContext = cfgGet("WikiChatbotPageContext");
        var usePageContext = Boolean(initialPageContext && typeof initialPageContext === "object");
        var currentMode = "graphrag";
        var conversationId = isEnhanced ? makeConversationId() : "";
        var welcomeText = "Hỏi về giống cây trồng, sâu bệnh, vùng trồng hoặc so sánh các giống đã duyệt trên WikiCrop.";

        function isOpen() {
            return Boolean(container && container.style.display === "flex");
        }

        function openChat() {
            if (!container) return;
            container.style.display = "flex";
            if (wrapper) addClass(wrapper, "is-chat-open");
            if (toggler) toggler.setAttribute("aria-expanded", "true");
            if (input && typeof input.focus === "function") input.focus();
        }

        function closeChat() {
            if (!container) return;
            container.style.display = "none";
            if (wrapper) removeClass(wrapper, "is-chat-open");
            if (toggler) toggler.setAttribute("aria-expanded", "false");
        }

        function toggleChat() {
            if (!container) return;
            if (!isOpen()) openChat();
            else closeChat();
        }

        if (toggler) {
            toggler.addEventListener("click", function (e) {
                if (e && typeof e.preventDefault === "function") e.preventDefault();
                toggleChat();
            });
        }

        if (closeBtn) {
            closeBtn.addEventListener("click", function () {
                closeChat();
                if (toggler && typeof toggler.focus === "function") toggler.focus();
            });
        }

        if (settingsBtn && toolbar) {
            settingsBtn.addEventListener("click", function () {
                var nextHidden = !toolbar.hidden;
                toolbar.hidden = nextHidden;
                settingsBtn.setAttribute("aria-expanded", nextHidden ? "false" : "true");
                if (nextHidden) removeClass(settingsBtn, "is-active");
                else addClass(settingsBtn, "is-active");
            });
        }

        if (expandBtn && container) {
            expandBtn.addEventListener("click", function () {
                var expanded = !hasClass(container, "is-expanded");
                if (expanded) addClass(container, "is-expanded");
                else removeClass(container, "is-expanded");
                expandBtn.setAttribute("aria-pressed", expanded ? "true" : "false");
                expandBtn.setAttribute("title", expanded ? "Thu gọn khung hỏi đáp" : "Mở rộng khung hỏi đáp");
                expandBtn.setAttribute("aria-label", expanded ? "Thu gọn khung hỏi đáp" : "Mở rộng khung hỏi đáp");
            });
        }

        if (typeof document.addEventListener === "function") {
            document.addEventListener("keydown", function (e) {
                if (e && e.key === "Escape" && isOpen()) {
                    closeChat();
                    if (toggler && typeof toggler.focus === "function") toggler.focus();
                }
            });
        }

        // Mode segmented buttons (A1 GraphRAG vs A0 Text-Only — tucked inside progressive-disclosure drawer)
        var modeButtons = [];
        if (container && typeof container.querySelectorAll === "function") {
            modeButtons = Array.prototype.slice.call(container.querySelectorAll("[data-chat-mode]"));
        }
        modeButtons.forEach(function (btn) {
            btn.addEventListener("click", function () {
                var nextMode = btn.getAttribute("data-chat-mode");
                if (nextMode !== "graphrag" && nextMode !== "text_only") return;
                currentMode = nextMode;
                modeButtons.forEach(function (other) {
                    var active = other.getAttribute("data-chat-mode") === currentMode;
                    if (active) addClass(other, "is-active");
                    else removeClass(other, "is-active");
                    other.setAttribute("aria-pressed", active ? "true" : "false");
                });
            });
        });

        function renderPageContextBar() {
            if (!pageCtxSlot || !isEnhanced) return;
            pageCtxSlot.textContent = "";
            if (!initialPageContext || typeof initialPageContext !== "object") {
                pageCtxSlot.hidden = true;
                return;
            }
            pageCtxSlot.hidden = false;
            var labelText = (graphFeatures && graphFeatures.pageTitle) || initialPageContext.title || "";
            if (usePageContext) {
                var textSpan = document.createElement("span");
                textSpan.className = "chat-ctx-text";
                textSpan.textContent = "Ngữ cảnh: " + labelText;
                pageCtxSlot.appendChild(textSpan);

                var dismissBtn = document.createElement("button");
                dismissBtn.type = "button";
                dismissBtn.className = "chat-ctx-toggle";
                dismissBtn.setAttribute("aria-label", "Tắt ngữ cảnh trang hiện tại");
                dismissBtn.textContent = "Bỏ";
                dismissBtn.addEventListener("click", function () {
                    usePageContext = false;
                    renderPageContextBar();
                });
                pageCtxSlot.appendChild(dismissBtn);
            } else {
                var mutedSpan = document.createElement("span");
                mutedSpan.className = "chat-ctx-text chat-ctx-muted";
                mutedSpan.textContent = "Đang hỏi toàn WikiCrop";
                pageCtxSlot.appendChild(mutedSpan);

                var restoreBtn = document.createElement("button");
                restoreBtn.type = "button";
                restoreBtn.className = "chat-ctx-toggle";
                restoreBtn.textContent = "Dùng trang này";
                restoreBtn.addEventListener("click", function () {
                    usePageContext = true;
                    renderPageContextBar();
                });
                pageCtxSlot.appendChild(restoreBtn);
            }
        }

        function starterPrompts() {
            var pageTitle = (graphFeatures && typeof graphFeatures.pageTitle === "string")
                ? graphFeatures.pageTitle.trim()
                : "";
            if (pageTitle) {
                return [
                    "Tóm tắt dữ liệu trang này",
                    "Giống này có kháng sâu bệnh không?",
                    "Có những giống nào trong đồ thị?"
                ];
            }
            return [
                "Có những giống nào trong đồ thị?",
                "Giống nào kháng bệnh đạo ôn?",
                "Tìm giống có thời gian sinh trưởng dưới 100 ngày"
            ];
        }

        function renderStarters() {
            if (!startersSlot || !isEnhanced) return;
            startersSlot.textContent = "";
            var wrap = document.createElement("div");
            wrap.className = "wikichatbot-starter-list";
            starterPrompts().forEach(function (promptText) {
                var btn = document.createElement("button");
                btn.type = "button";
                btn.className = "wikichatbot-starter-btn";
                btn.textContent = promptText;
                btn.addEventListener("click", function () {
                    sendQuery(promptText);
                });
                wrap.appendChild(btn);
            });
            startersSlot.appendChild(wrap);
            startersSlot.hidden = false;
        }

        function hideStarters() {
            if (startersSlot) startersSlot.hidden = true;
        }

        function clearOldSuggestions() {
            if (!messages || typeof messages.querySelectorAll !== "function") return;
            var old = messages.querySelectorAll(".wikichatbot-suggestions");
            Array.prototype.forEach.call(old, function (node) {
                if (node && node.parentNode && typeof node.parentNode.removeChild === "function") {
                    node.parentNode.removeChild(node);
                }
            });
        }

        function resetConversation() {
            if (!messages) return;
            if (isEnhanced) {
                conversationId = makeConversationId();
            }
            messages.textContent = "";
            var welcomeDiv = document.createElement("div");
            welcomeDiv.className = "bot-msg wikichatbot-welcome";
            welcomeDiv.textContent = welcomeText;
            messages.appendChild(welcomeDiv);
            renderStarters();
            if (input && typeof input.focus === "function") input.focus();
        }

        if (newBtn) {
            newBtn.addEventListener("click", resetConversation);
        }

        if (isEnhanced) {
            renderPageContextBar();
            renderStarters();
        }

        function statusLabel(status, reasons) {
            if (
                isEnhanced &&
                status === "refused" &&
                Array.isArray(reasons) &&
                reasons.indexOf("authorization_failed") !== -1
            ) {
                return "Yêu cầu đăng nhập";
            }
            switch (status) {
                case "answered": return "Đã kiểm chứng";
                case "partial": return "Trả lời một phần";
                case "refused": return "Chưa đủ bằng chứng";
                case "out_of_scope": return "Ngoài phạm vi";
                case "error": return "Lỗi dịch vụ";
                default: return "";
            }
        }

        function appendFormattedAnswer(containerEl, answerText) {
            var text = String(answerText || "");
            var lines = text.split("\n");
            var hasBullets = lines.some(function (line) {
                return /^\s*-\s+/.test(line);
            });
            if (!isEnhanced || !hasBullets) {
                containerEl.textContent = text;
                return;
            }
            var currentList = null;
            lines.forEach(function (line) {
                var bulletMatch = line.match(/^\s*-\s+(.*)$/);
                if (bulletMatch) {
                    if (!currentList) {
                        currentList = document.createElement("ul");
                        currentList.className = "wikichatbot-answer-list";
                        containerEl.appendChild(currentList);
                    }
                    var li = document.createElement("li");
                    li.textContent = bulletMatch[1];
                    currentList.appendChild(li);
                } else {
                    currentList = null;
                    if (line.trim()) {
                        var p = document.createElement("p");
                        p.className = "wikichatbot-answer-para";
                        p.textContent = line;
                        containerEl.appendChild(p);
                    }
                }
            });
        }

        function sendQuery(rawText) {
            if (!messages) return;
            var text = String(rawText || "").trim();
            if (!text) return;

            hideStarters();
            if (isEnhanced) {
                clearOldSuggestions();
            }

            // 1. Hiện tin nhắn User
            var userDiv = document.createElement("div");
            userDiv.className = "user-msg";
            userDiv.textContent = text;
            messages.appendChild(userDiv);
            messages.scrollTop = messages.scrollHeight;

            // 2. Hiệu ứng đang nhập
            var loadingDiv = document.createElement("div");
            loadingDiv.className = "bot-msg wikichatbot-loading";
            loadingDiv.style.fontStyle = "italic";
            loadingDiv.textContent = "Đang suy nghĩ...";
            messages.appendChild(loadingDiv);
            messages.scrollTop = messages.scrollHeight;

            // 3. Gọi API
            var apiUrl = cfgGet("WikiChatbotApiUrl") || "http://localhost:8000/ask";
            var controller = new AbortController();
            var settled = false;
            var timer = setTimeout(function () {
                controller.abort();
                finish("Yêu cầu đã hết thời gian. Vui lòng thử lại.");
            }, 30000);

            function finish(answerOrData) {
                if (settled) return;
                settled = true;
                clearTimeout(timer);
                if (!loadingDiv.parentNode) return;
                var botDiv = document.createElement("div");
                botDiv.className = "bot-msg";

                if (typeof answerOrData === "string") {
                    botDiv.textContent = answerOrData;
                    loadingDiv.replaceWith(botDiv);
                    messages.scrollTop = messages.scrollHeight;
                    return;
                }

                var data = answerOrData;
                var hasGraphMeta = Boolean(
                    data && (
                        typeof data.status === "string" ||
                        (Array.isArray(data.citations) && data.citations.length > 0) ||
                        (Array.isArray(data.suggestions) && data.suggestions.length > 0) ||
                        (data.release && data.release.stale)
                    )
                );

                if (!hasGraphMeta) {
                    botDiv.textContent = data.answer;
                    loadingDiv.replaceWith(botDiv);
                    messages.scrollTop = messages.scrollHeight;
                    return;
                }

                var metaRow = document.createElement("div");
                metaRow.className = "wikichatbot-msg-meta";
                var metaHasItems = false;

                var badgeText = statusLabel(data.status, data.reasons);
                if (badgeText) {
                    var badge = document.createElement("span");
                    var isAuth = isEnhanced && data.status === "refused" && Array.isArray(data.reasons) && data.reasons.indexOf("authorization_failed") !== -1;
                    badge.className = "wikichatbot-status wikichatbot-status-" + (isAuth ? "auth" : data.status);
                    badge.textContent = badgeText;
                    metaRow.appendChild(badge);
                    metaHasItems = true;
                }

                if (isEnhanced && data.mode === "text_only") {
                    var modeTag = document.createElement("span");
                    modeTag.className = "wikichatbot-mode-tag";
                    modeTag.textContent = "Văn bản (A0)";
                    metaRow.appendChild(modeTag);
                    metaHasItems = true;
                }

                if (isEnhanced && (data.status === "answered" || data.status === "partial")) {
                    var copyBtn = document.createElement("button");
                    copyBtn.type = "button";
                    copyBtn.className = "wikichatbot-copy-btn";
                    copyBtn.textContent = "Sao chép";
                    copyBtn.addEventListener("click", function () {
                        if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
                            navigator.clipboard.writeText(String(data.answer || "")).then(function () {
                                copyBtn.textContent = "Đã chép";
                                setTimeout(function () { copyBtn.textContent = "Sao chép"; }, 1500);
                            }, function () {});
                        }
                    });
                    metaRow.appendChild(copyBtn);
                    metaHasItems = true;
                }

                if (metaHasItems) {
                    botDiv.appendChild(metaRow);
                }

                if (data.release && data.release.stale) {
                    var staleNote = document.createElement("div");
                    staleNote.className = "wikichatbot-stale-note";
                    staleNote.textContent = "Cảnh báo: Đồ thị hiện hành đã cũ.";
                    botDiv.appendChild(staleNote);
                }

                var bodyDiv = document.createElement("div");
                bodyDiv.className = "wikichatbot-answer-text";
                appendFormattedAnswer(bodyDiv, data.answer);
                botDiv.appendChild(bodyDiv);

                // Direct login CTA on 403 authorization_failed
                if (
                    isEnhanced &&
                    Array.isArray(data.reasons) &&
                    data.reasons.indexOf("authorization_failed") !== -1 &&
                    graphFeatures &&
                    safeHref(graphFeatures.loginUrl)
                ) {
                    var authRow = document.createElement("div");
                    authRow.className = "wikichatbot-action-row";
                    var loginLink = document.createElement("a");
                    loginLink.className = "wikichatbot-action-link";
                    loginLink.href = safeHref(graphFeatures.loginUrl);
                    loginLink.textContent = "Đăng nhập WikiCrop";
                    authRow.appendChild(loginLink);
                    botDiv.appendChild(authRow);
                }

                // Interactive disambiguation buttons when entity linker reports ambiguity
                var ambiguities = data.diagnostics && Array.isArray(data.diagnostics.ambiguities)
                    ? data.diagnostics.ambiguities
                    : [];
                if (isEnhanced && ambiguities.length > 0) {
                    var disambigWrap = document.createElement("div");
                    disambigWrap.className = "wikichatbot-disambig";
                    var disambigRow = document.createElement("div");
                    disambigRow.className = "wikichatbot-chip-row";
                    var seenLabels = {};
                    ambiguities.forEach(function (amb) {
                        var candidates = amb && Array.isArray(amb.candidates) ? amb.candidates : [];
                        candidates.forEach(function (cand) {
                            var candLabel = cand && (cand.label || cand.entity_id) ? String(cand.label || cand.entity_id) : "";
                            if (!candLabel || seenLabels[candLabel]) return;
                            seenLabels[candLabel] = true;
                            var cBtn = document.createElement("button");
                            cBtn.type = "button";
                            cBtn.className = "wikichatbot-chip wikichatbot-chip-accent";
                            cBtn.textContent = candLabel;
                            cBtn.addEventListener("click", function () {
                                sendQuery("Thông tin về " + candLabel + "?");
                            });
                            disambigRow.appendChild(cBtn);
                        });
                    });
                    if (disambigRow.children.length > 0) {
                        disambigWrap.appendChild(disambigRow);
                        botDiv.appendChild(disambigWrap);
                    }
                }

                if (Array.isArray(data.citations) && data.citations.length > 0) {
                    var citWrap = document.createElement(isEnhanced ? "details" : "div");
                    citWrap.className = "wikichatbot-citations";
                    if (isEnhanced && data.citations.length === 1) {
                        citWrap.setAttribute("open", "open");
                    }
                    var citHead = document.createElement(isEnhanced ? "summary" : "div");
                    citHead.className = "wikichatbot-citations-head";
                    var citTitle = document.createElement("strong");
                    citTitle.textContent = data.citations.length === 1
                        ? "Nguồn trích dẫn"
                        : data.citations.length + " nguồn trích dẫn";
                    citHead.appendChild(citTitle);

                    if (isEnhanced && graphFeatures && safeHref(graphFeatures.graphUrl)) {
                        var graphLink = document.createElement("a");
                        graphLink.className = "wikichatbot-graph-link";
                        graphLink.href = safeHref(graphFeatures.graphUrl);
                        graphLink.textContent = "Mở đồ thị";
                        citHead.appendChild(graphLink);
                    }
                    citWrap.appendChild(citHead);

                    var list = document.createElement("ul");
                    data.citations.forEach(function (cit) {
                        if (!cit || typeof cit !== "object") return;
                        var li = document.createElement("li");
                        var href = safeHref(cit.url);
                        if (href) {
                            var a = document.createElement("a");
                            a.href = href;
                            a.rel = "noopener";
                            a.textContent = (cit.page_title || "WikiCrop") + (cit.revision_id ? " (rev #" + cit.revision_id + ")" : "");
                            li.appendChild(a);
                        } else {
                            var spanTitle = document.createElement("span");
                            spanTitle.textContent = cit.page_title || "WikiCrop";
                            li.appendChild(spanTitle);
                        }
                        if (typeof cit.span === "string" && cit.span.trim()) {
                            var quote = document.createElement("span");
                            quote.className = "wikichatbot-quote";
                            quote.textContent = ' — "' + cit.span.trim().slice(0, 120) + '"';
                            li.appendChild(quote);
                        }
                        list.appendChild(li);
                    });
                    citWrap.appendChild(list);
                    botDiv.appendChild(citWrap);
                }

                // Up to 2 quiet follow-up prompts on the latest reply only
                if (isEnhanced && Array.isArray(data.suggestions) && data.suggestions.length > 0) {
                    var sugWrap = document.createElement("div");
                    sugWrap.className = "wikichatbot-suggestions";
                    var sugRow = document.createElement("div");
                    sugRow.className = "wikichatbot-chip-row";
                    data.suggestions.slice(0, 2).forEach(function (sugText) {
                        if (typeof sugText !== "string" || !sugText.trim()) return;
                        var sBtn = document.createElement("button");
                        sBtn.type = "button";
                        sBtn.className = "wikichatbot-chip";
                        sBtn.textContent = sugText.trim();
                        sBtn.addEventListener("click", function () {
                            sendQuery(sugText.trim());
                        });
                        sugRow.appendChild(sBtn);
                    });
                    if (sugRow.children.length > 0) {
                        sugWrap.appendChild(sugRow);
                        botDiv.appendChild(sugWrap);
                    }
                }

                loadingDiv.replaceWith(botDiv);
                messages.scrollTop = messages.scrollHeight;
            }

            var payload = { query: text };
            if (isEnhanced) {
                payload.mode = currentMode;
                if (conversationId) {
                    payload.conversation_id = conversationId;
                }
            }
            var pageContext = cfgGet("WikiChatbotPageContext");
            if (pageContext && typeof pageContext === "object" && (!isEnhanced || usePageContext)) {
                payload.page_context = pageContext;
            }

            fetch(apiUrl, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
                signal: controller.signal
            })
            .then(function (response) {
                return response.json().then(function (data) {
                    return { ok: response.ok, data: data };
                }, function () {
                    if (!response.ok) throw new Error("request");
                    return { ok: true, data: null };
                });
            })
            .then(function (result) {
                var data = result.data;
                if (data && !Array.isArray(data) && typeof data.answer === "string" && data.answer.trim()) {
                    finish(data);
                } else if (!result.ok) {
                    finish("Không nhận được phản hồi. Vui lòng thử lại.");
                } else {
                    finish("Không nhận được phản hồi hợp lệ.");
                }
            })
            .catch(function () {
                finish("Không nhận được phản hồi. Vui lòng thử lại.");
            });
        }

        function sendMessage() {
            if (!input || !messages) return;
            var text = input.value.trim();
            if (!text) return;
            input.value = "";
            sendQuery(text);
        }

        if (sendBtn) sendBtn.addEventListener("click", sendMessage);
        if (input) {
            input.addEventListener("keydown", function (e) {
                if (e.key === "Enter" && !e.isComposing) {
                    if (typeof e.preventDefault === "function") e.preventDefault();
                    sendMessage();
                }
            });
        }

        // Cross-surface integration: ArticleGraphPanel, source dialog, and Special:WikiKGGraph
        if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
            window.addEventListener("wikikg:ask", function (event) {
                var detail = event && event.detail ? event.detail : {};
                openChat();
                if (typeof detail.query === "string" && detail.query.trim()) {
                    sendQuery(detail.query.trim());
                }
            });
        }
    });
}());
