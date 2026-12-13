<script lang="ts">
  import 'katex/dist/katex.min.css'
  import { tick } from 'svelte'
  import { clampWidth, DEFAULT_WIDTH, MIN_WIDTH, readWidth, WIDTH_KEY } from './chatWidth'
  import { contextLabel, type PageContext, type Pick } from './context'
  import Dropdown from './Dropdown.svelte'
  import { BOOK_ICON, type CitableDocs, type Cite, citeLabel, renderMarkdown, renderMaths, selectedMarkdown, splitVisuals } from './markdown'
  import { fetchIndexSections, type IndexSection } from './api'
  import { CardHover } from './cardHover.svelte'
  import CitationCard from './CitationCard.svelte'
  import NoteEdits from './NoteEdits.svelte'
  import { FLASHCARD_ICON } from './flashcards'
  import { EFFORTS, MODELS } from './models'
  import { setEffort, setModel, settings } from './settings.svelte'
  import { MODES } from './modes'
  import ChatSwitcher from './ChatSwitcher.svelte'
  import PendingCard from './PendingCard.svelte'
  import QuizCard from './QuizCard.svelte'
  import HintDeck from './HintDeck.svelte'
  import { streamFade } from './streamFade'
  import { fullImage, imageFiles, MAX_PASTED, readPastedImage } from './pasted'
  import ImagePreview from './ImagePreview.svelte'
  import Visual from './Visual.svelte'
  import { newId } from './saving'
  import { CODE_STEP, ongoing, sourceStep, stepLabel } from './steps'
  import { type Chat, type ChatMessage, chatOf, chatTitle, type Topic, type Workspace } from './workspace.svelte'

  type Props = {
    workspace: Workspace
    /**
     * Whether the panel is showing. Closing it hides it and takes off the attached spot;
     * the chat stays with its topic.
     */
    open?: boolean
    /** Called after the close button hides the panel, so focus can go back to the toggle. */
    onclose?: () => void
    /** Send the topic's draft. Defaults to asking with only the attached context. */
    onsend?: (topicId: string) => void
    /** Show where a context chip or a citation points: switch to its tab, go to the page and flash the spot. */
    onreveal?: (target: Pick & { docId: string; heading?: string }) => void
    /** Make flashcards from a discussion, up to one of its answers. */
    onflashcards?: (chatId: string, messageId: string) => void
  }

  let { workspace, open = $bindable(false), onclose, onsend, onreveal, onflashcards }: Props = $props()

  let topic = $derived(workspace.activeTopic)
  /** The topic's open discussion. */
  let chat = $derived(topic && chatOf(topic))
  let composer = $state<HTMLTextAreaElement>()
  let log = $state<HTMLElement>()
  let panel = $state<HTMLElement>()

  // The panel's width in pixels. Drag its left edge to change it; it is remembered across reloads.
  let width = $state(clampWidth(readWidth()))
  let resizing = $state(false)

  function setWidth(px: number) {
    width = clampWidth(px)
    try {
      localStorage.setItem(WIDTH_KEY, String(width))
    } catch {
      // Storage can be unavailable (private windows); the width just isn't remembered.
    }
  }

  function startResize(event: PointerEvent) {
    if (event.button !== 0) return
    event.preventDefault()
    const handle = event.currentTarget as HTMLElement
    handle.setPointerCapture?.(event.pointerId)
    const startX = event.clientX
    const startWidth = width
    resizing = true
    const move = (e: PointerEvent) => setWidth(startWidth + startX - e.clientX)
    const stop = () => {
      resizing = false
      handle.removeEventListener('pointermove', move)
      handle.removeEventListener('pointerup', stop)
      handle.removeEventListener('pointercancel', stop)
    }
    handle.addEventListener('pointermove', move)
    handle.addEventListener('pointerup', stop)
    handle.addEventListener('pointercancel', stop)
  }

  function onHandleKeydown(event: KeyboardEvent) {
    // The left edge moves with the arrow keys: left widens the panel, right narrows it.
    const step = event.shiftKey ? 64 : 16
    if (event.key === 'ArrowLeft') setWidth(width + step)
    else if (event.key === 'ArrowRight') setWidth(width - step)
    else return
    event.preventDefault()
  }

  // Focus the question box when the panel opens or the topic changes under it.
  $effect(() => {
    if (open && topic) tick().then(() => composer?.focus({ preventScroll: true }))
  })

  /** How many of the topic's PDFs the backend is still indexing. */
  let indexingCount = $derived(
    topic?.docIds.filter((id) => {
      const status = workspace.indexing[id]?.status
      return status === 'uploading' || status === 'queued' || status === 'indexing'
    }).length ?? 0,
  )


  // The model that answers, picked next to the send button, and how hard it works, in the menu
  // right of it. Both are settings saved with the workspace (see settings.svelte.ts).
  $effect(() => {
    workspace.answerModel = settings.model
  })
  $effect(() => {
    workspace.answerEffort = settings.effort
  })
  /** "Thought for 4s", for an answer's finished thinking. */
  function thoughtFor(seconds: number | undefined): string {
    if (seconds === undefined || seconds < 1) return 'Thought for a moment'
    return seconds < 60 ? `Thought for ${Math.round(seconds)}s` : `Thought for ${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`
  }

  // The question box grows with its text (up to its max-height, then it scrolls).
  $effect(() => {
    void topic?.draft
    if (!composer) return
    composer.style.height = 'auto'
    composer.style.height = `${composer.scrollHeight}px`
  })


  /**
   * Whether a question was about a spot the reader clicked or selected. Questions
   * asked without one carry the open page, which is always included, so they get no chip.
   */
  function pointedAt(context: PageContext) {
    return !!(context.point || context.selection)
  }

  /** Whether an answer's newest step is still running ("Writing a quiz…"), which then says it is busy. */
  function stepRunning(message: ChatMessage) {
    const last = message.steps?.at(-1)
    return message.status === 'streaming' && last !== undefined && ongoing(last)
  }

  /** The chip's name, with the PDF's name when the topic has several; a note's title is the note's name. */
  function chipName(context: PageContext) {
    const several = (topic?.docIds.length ?? 0) > 1
    const name = workspace.docName(context.docId) || context.docName
    if (context.title) return name
    return several ? `${contextLabel(context)} · ${name}` : contextLabel(context)
  }

  /** A chip's name with its maths typeset. */
  function chipHtml(context: PageContext) {
    return renderMaths(chipName(context), { inline: true })
  }

  /**
   * What the question box asks for. A Socratic session about the attached spot starts with
   * what to focus on, which is optional; once the model has asked a Socratic question, the
   * box takes the reader's answer.
   */
  function placeholder(t: Topic, c: Chat) {
    if (c.mode === 'socratic' && t.context) return 'What should it focus on? (optional)'
    if (c.mode === 'socratic' && c.messages.at(-1)?.mode === 'socratic') return 'Answer, or ask for a hint…'
    if (!t.context) return 'Ask a question…'
    return `Ask about ${t.context.title ? chipName(t.context) : contextLabel(t.context)}…`
  }

  /** Whether a message of the reader's starts a Socratic session (rather than answering in one). */
  function startsSession(c: Chat, index: number) {
    const before = c.messages.findLast((m, i) => i < index && m.role === 'user')
    return c.messages[index].mode === 'socratic' && before?.mode !== 'socratic'
  }

  // Follow the newest message, also while an answer streams in, but only while the reader is at
  // the bottom: scrolling up to read stops the following, and scrolling back down resumes it.
  // Any move upwards counts, even inside the bottom margin, because the follow's own jumps to the
  // bottom would otherwise cut a smooth wheel or trackpad scroll short before it got anywhere.
  const NEAR_BOTTOM = 24
  let following = true
  let followed: { chat?: string; length: number } = { length: 0 }
  let last = { top: 0, height: 0 }

  function onLogScroll() {
    citeHover.close()
    if (!log) return
    placeReply()
    const { scrollTop: top, scrollHeight: height, clientHeight } = log
    // Shrinking content pulls scrollTop up too, which is not the reader scrolling.
    const up = top < last.top && height >= last.height
    last = { top, height }
    if (up) following = false
    else if (height - top - clientHeight <= NEAR_BOTTOM) following = true
  }

  // A wheel turn upwards stops following at once, before its smooth scroll has moved anything.
  function onLogWheel(event: WheelEvent) {
    if (event.deltaY < 0) following = false
  }

  // Selecting text in an answer shows a Reply button over the selection, which quotes it in the question box.
  let reply = $state<{ text: string; x: number; y: number }>()

  function placeReply() {
    const selection = document.getSelection()
    const range = selection && !selection.isCollapsed && selection.rangeCount ? selection.getRangeAt(0) : undefined
    const answer = (node: Node | null | undefined) =>
      (node instanceof Element ? node : node?.parentElement)?.closest('.message.assistant .markdown:not(.thought-text)')
    const inside = range && answer(range.startContainer)
    if (!range || !inside || inside !== answer(range.endContainer) || !log?.contains(inside)) {
      reply = undefined
      return
    }
    const text = selectedMarkdown(range)
    const box = range.getBoundingClientRect?.()
    const bounds = log.getBoundingClientRect()
    // Hidden once the selection is scrolled out of the chat.
    if (!text || !box || box.bottom < bounds.top || box.top > bounds.bottom) reply = undefined
    else reply = { text, x: Math.min(Math.max(box.left + box.width / 2, bounds.left + 40), bounds.right - 40), y: Math.max(box.top, bounds.top) }
  }

  function replyToSelection() {
    if (!topic || !reply) return
    workspace.quoteReply(topic.id, reply.text)
    document.getSelection()?.removeAllRanges()
    reply = undefined
    focus()
  }

  function openChat(chatId: string) {
    if (!topic) return
    workspace.selectChat(topic.id, chatId)
    focus()
  }

  function split(messageId: string) {
    if (!topic) return
    workspace.splitChat(topic.id, messageId)
    focus()
  }

  $effect(() => {
    if (!chat) return
    void chat.messages.at(-1)?.text
    void chat.messages.at(-1)?.steps?.length
    void chat.messages.at(-1)?.thinking
    const length = chat.messages.length
    // A new question, or another discussion, always starts at the bottom. A question arrives with
    // its answer's placeholder after it, so look at everything added since the last run.
    const sent = chat.messages.slice(followed.length).some((m) => m.role === 'user')
    if (sent || followed.chat !== chat.id) following = true
    followed = { chat: chat.id, length }
    if (following) tick().then(() => log && (log.scrollTop = log.scrollHeight))
  })

  /** The topic's PDF names, so answers' citations of them become links. */
  let docNames = $derived(topic?.docIds.map((id) => workspace.docs[id]?.name).filter((n): n is string => !!n) ?? [])

  /** Each PDF's name as the reader sees it, for citations' text. */
  let titles = $derived(
    Object.fromEntries((topic?.docIds ?? []).filter((id) => workspace.docs[id]).map((id) => [workspace.docs[id].name, workspace.docName(id)])),
  )

  // The backend calls the uploaded PDFs D1, D2, … in tab order, and the model sometimes cites them that way.
  let aliases = $derived(
    Object.fromEntries(
      (topic?.docIds ?? [])
        .filter((id) => workspace.indexing[id]?.serverId && workspace.docs[id])
        .map((id, i) => [`D${i + 1}`, workspace.docs[id].name]),
    ),
  )

  /** What an answer's citations can point at; a bare "(p. 12)" means the PDF its question was asked in. */
  function citable(index: number): CitableDocs {
    const asked = chat?.messages.findLast((m, i) => i < index && m.role === 'user')?.context?.docName
    const current = asked && docNames.includes(asked) ? asked : docNames.length === 1 ? docNames[0] : undefined
    return { names: docNames, aliases, current, titles }
  }

  /** Show the page a citation in an answer points at, in the topic's PDF of that name. */
  function openCite(cite: Cite) {
    const docId = topic?.docIds.find((id) => workspace.docs[id]?.name === cite.doc)
    citeHover.close()
    if (docId && cite.heading) onreveal?.({ docId, page: 1, heading: cite.heading })
    else if (docId && cite.page) onreveal?.({ docId, page: cite.page })
  }

  /** Show the note an edit in an answer changed, at that section. */
  function openEdited(serverId: string, section: string) {
    const docId = topic && workspace.noteOf(topic, serverId)
    if (docId) onreveal?.({ docId, page: 1, ...(section !== 'end' && { heading: section }) })
  }

  function onCitationClick(event: MouseEvent) {
    // A plot in an answer opens at full size.
    const plot = (event.target as Element).closest<HTMLImageElement>('.markdown img.plot')
    if (plot) {
      preview = plot.src
      return
    }
    const citation = (event.target as Element).closest<HTMLElement>('.citation')
    if (!citation || !topic) return
    event.preventDefault()
    openCite({ doc: citation.dataset.doc!, page: Number(citation.dataset.page), ...(citation.dataset.heading && { heading: citation.dataset.heading }) })
  }

  /** A book icon's card: the places it cites, with each PDF's section headings fetched once. */
  const citeHover = new CardHover(300)
  let hoveredCites = $state<Cite[]>([])
  let citeSections = $state<Record<string, IndexSection[]>>({})
  const fetchingSections = new Set<string>()

  function citeIcon(event: Event): HTMLElement | null {
    return (event.target as Element | null)?.closest?.<HTMLElement>('.cite-icon') ?? null
  }

  function showCites(icon: HTMLElement) {
    let cites: Cite[]
    try {
      cites = JSON.parse(icon.dataset.cites ?? '[]')
    } catch {
      return
    }
    for (const cite of cites) {
      const id = topic?.docIds.find((d) => workspace.docs[d]?.name === cite.doc)
      const serverId = id && workspace.indexing[id]?.serverId
      if (!id || !serverId || workspace.docs[id]?.note || fetchingSections.has(id)) continue
      fetchingSections.add(id)
      fetchIndexSections(serverId)
        .then((sections) => (citeSections[id] = sections))
        .catch(() => fetchingSections.delete(id))
    }
    citeHover.show('cite', () => {
      hoveredCites = cites
      const rect = icon.getBoundingClientRect()
      // Kept inside the window: the card is 13rem wide and centred on the icon.
      const half = 6.5 * parseFloat(getComputedStyle(document.documentElement).fontSize) + 8
      const x = Math.min(Math.max(rect.left + rect.width / 2, half), window.innerWidth - half)
      const below = rect.top < 120
      return { x, y: below ? rect.bottom + 6 : rect.top - 6, below }
    })
  }

  function onCiteOver(event: Event) {
    const icon = citeIcon(event)
    if (icon) showCites(icon)
  }

  function onCiteOut(event: Event) {
    if (citeIcon(event)) citeHover.leave()
  }

  /** Put the cursor in the question box. */
  export function focus() {
    composer?.focus({ preventScroll: true })
  }

  /**
   * Hide the panel. What was attached to the next question goes too, and its marker fades.
   * With `refocus` false, focus is not sent back to the chat toggle.
   */
  export function close(refocus = true) {
    open = false
    if (topic?.context) workspace.clearContext(topic.id)
    if (refocus) onclose?.()
    // An inert panel does not always give up focus at once, which would leave keys typing into it.
    else if (panel?.contains(document.activeElement)) (document.activeElement as HTMLElement).blur()
  }

  function send(event?: SubmitEvent) {
    event?.preventDefault()
    if (!topic || !workspace.canSend(topic.id)) return
    if (onsend) onsend(topic.id)
    else workspace.ask(topic.id)
  }

  /** Ask a question whose answer failed again, with anything typed since added to it. */
  function retry(answerId: string) {
    if (topic && workspace.retry(topic.id, answerId)) send()
  }

  /** A pasted image shown full size, over everything. */
  let preview: string | undefined = $state()

  /** Add pasted or dropped images to the next question; text in the same paste goes in as usual. */
  async function attachImages(files: File[]) {
    if (!topic || !files.length) return
    const topicId = topic.id
    const room = MAX_PASTED - (topic.images?.length ?? 0)
    const read = await Promise.all(files.slice(0, Math.max(0, room)).map((f) => readPastedImage(f, newId()).catch(() => undefined)))
    workspace.addImages(topicId, read.filter((i) => !!i))
  }

  function onComposerPaste(event: ClipboardEvent) {
    const files = imageFiles(event.clipboardData)
    if (!files.length) return
    // Copying an image from a web page also brings its address or alt text as text; the image is what was meant.
    event.preventDefault()
    void attachImages(files)
  }

  function onComposerDrop(event: DragEvent) {
    const files = imageFiles(event.dataTransfer)
    if (!files.length) return
    event.preventDefault()
    void attachImages(files)
    composer?.focus()
  }

  function onComposerKeydown(event: KeyboardEvent) {
    // Enter sends, Shift+Enter starts a new line, as in most chat apps.
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault()
      send()
    }
  }
</script>

<svelte:document onselectionchange={placeReply} />

{#if preview}<ImagePreview src={preview} onclose={() => (preview = undefined)} />{/if}

<svelte:window
  onresize={() => (width = clampWidth(width))}
  onkeydown={(e) => {
    // Escape takes off the attached spot while focus is in the panel (unless a menu in it took
    // the Escape to close itself). It never closes the panel: browsers use it to leave full screen.
    if (e.key === 'Escape' && !e.defaultPrevented && open && panel?.contains(document.activeElement)) {
      if (topic?.context) workspace.clearContext(topic.id)
      else if (topic?.quote) workspace.clearQuote(topic.id)
    }
  }}
/>

<!-- Stays mounted while closed so it can slide; inert keeps it out of focus and screen readers. -->
<aside
  class="chat-panel"
  class:open
  class:resizing
  style:--width={`${width}px`}
  id="chat-panel"
  aria-label="Chat"
  inert={!open}
  bind:this={panel}
>
  <!-- A focusable separator is an interactive widget (like a slider), which Svelte's check does not know. -->
  <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
  <div
    class="resize-handle"
    role="separator"
    aria-label="Resize chat"
    aria-orientation="vertical"
    aria-valuenow={width}
    aria-valuemin={MIN_WIDTH}
    tabindex="0"
    onpointerdown={startResize}
    ondblclick={() => setWidth(DEFAULT_WIDTH)}
    onkeydown={onHandleKeydown}
  ></div>
  <div class="inner">
    <div class="top">
      <!-- The open discussion's title, which opens the list of the topic's discussions. -->
      {#if topic}<ChatSwitcher {workspace} {topic} onpick={focus} />{:else}<span class="spacer"></span>{/if}
      <div class="actions">
        <button
          type="button"
          class="new-chat"
          disabled={!chat?.messages.length}
          onclick={() => {
            if (!topic) return
            workspace.newChat(topic.id)
            focus()
          }}>New chat</button
        >
        <!-- In the window's top right corner, exactly where the Chat icon is while the chat is closed. -->
        <button type="button" class="icon-button" aria-label="Close chat" aria-keyshortcuts="C" onclick={() => close()}>
          <span class="tip" aria-hidden="true">Close chat <kbd>C</kbd></span>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg>
        </button>
      </div>
    </div>

    {#if topic && chat}
      <!-- Citations are links inside the answers' HTML, so their clicks are handled here. -->
      <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
      <div class="messages" role="log" aria-label={`Chat in ${topic.name}`} bind:this={log} onclick={onCitationClick} onpointerover={onCiteOver} onpointerout={onCiteOut} onfocusin={onCiteOver} onfocusout={onCiteOut} onscroll={onLogScroll} onwheel={onLogWheel}>
        {#each chat.messages as message, index (message.id)}
          <!-- Only the model's side of a Socratic session is marked; the reader's messages look as always. -->
          <div
            class="message {message.role}"
            class:socratic={message.role === 'assistant' && message.mode === 'socratic'}
            class:quiz={message.role === 'assistant' && (message.mode === 'quiz' || !!message.quiz)}
            class:error={message.status === 'error'}
            class:waiting={message.status === 'streaming' && !message.text}
          >
            <!-- What the reader typed is only what to focus on, or nothing, so the message says what it starts. -->
            {#if message.role === 'user' && message.mode === 'quiz'}
              <span class="session-start">Quiz</span>
            {:else if message.role === 'user' && startsSession(chat, index)}
              <span class="session-start">Socratic session</span>
            {/if}
            {#if message.quote}<blockquote class="quoted markdown">{@html renderMaths(message.quote, { inline: true })}</blockquote>{/if}
            {#if message.images?.length}
              <div class="pasted small">
                {#each message.images as image (image.id)}
                  <button type="button" class="pasted-image" aria-label="Show the image" onclick={() => (preview = fullImage(image))}>
                    <img src={image.thumbnail} alt="Pasted" />
                  </button>
                {/each}
              </div>
            {/if}
            {#if message.context && pointedAt(message.context)}
              <button
                type="button"
                class="chip small"
                onclick={() => onreveal?.(message.context!)}
              >
                {#if message.context.thumbnail}<img src={message.context.thumbnail} alt="" />{/if}
                <span class="inline-maths">{@html chipHtml(message.context)}</span>
              </button>
            {/if}
            {#if message.role === 'assistant' && message.thinking}
              <!-- The API's summary of the model's thinking, folded away; it never sends the thinking itself. -->
              {@const live = message.status === 'streaming' && !message.text}
              <details class="thought">
                <summary>
                  <span class:thinking={live}>{live ? 'Thinking…' : thoughtFor(message.thinkingSeconds)}</span>
                  <svg class="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
                </summary>
                <div class="thought-text markdown">{@html renderMarkdown(message.thinking)}</div>
              </details>
            {/if}
            {#if message.steps?.length}
              <ul class="steps" aria-label="Looked up">
                {#each message.steps as step, i (i)}
                  {@const running = message.status === 'streaming' && i === message.steps.length - 1}
                  {@const source = sourceStep(step, docNames)}
                  {#if source}
                    {@const id = topic.docIds.find((d) => workspace.docs[d]?.name === source.doc)}
                    <li>
                      {source.verb} <span class="inline-maths">{@html renderMaths(id ? workspace.docName(id) : source.doc, { inline: true })}</span
                      >{#if source.cites?.[0]?.heading}, § <span class="inline-maths">{@html renderMaths(source.cites[0].heading, { inline: true })}</span
                        >{source.more ?? ''}{/if}{#if source.cites?.length}<button
                          type="button"
                          class="citation cite-icon"
                          data-doc={source.doc}
                          data-page={source.cites[0].page}
                          data-cites={JSON.stringify(source.cites)}
                          aria-label={source.cites.map((c) => citeLabel(c, id ? workspace.docName(id) : undefined)).join('; ')}>{@html BOOK_ICON}</button
                        >{/if}
                    </li>
                  {:else if step === CODE_STEP}
                    <!-- The code the model ran here and what it printed, folded away. -->
                    {@const run = message.runs?.[message.steps.slice(0, i).filter((s) => s === CODE_STEP).length]}
                    <li class="code-step">
                      <details>
                        <summary>
                          <span class:thinking={running}>{stepLabel(step, running)}</span>
                          <svg class="chevron" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
                        </summary>
                        {#each run?.code ?? [] as code, k (k)}<pre class="code">{code}</pre>{/each}
                        {#if run?.output.length}<pre class="code output">{run.output.join('\n')}</pre>{/if}
                      </details>
                    </li>
                  {:else}
                    <li><span class="inline-maths" class:thinking={running && ongoing(step)}>{@html renderMaths(stepLabel(step, running), { inline: true })}</span></li>
                  {/if}
                {/each}
              </ul>
            {/if}
            {#if message.edits?.length}
              <NoteEdits {workspace} topicId={topic.id} messageId={message.id} edits={message.edits} onopen={openEdited} />
            {/if}
            {#if message.status === 'streaming' && !message.text && !message.thinking && !stepRunning(message)}
              <span class="thinking">{message.mode === 'quiz' ? 'Writing a quiz…' : 'Thinking…'}</span>
            {:else if message.status === 'streaming' && !message.text}
              <!-- Still thinking: the row above says so. -->
            {:else if message.role === 'assistant'}
              {#if message.text || !message.quiz}
                <!-- Answers are Markdown with LaTeX maths; renderMarkdown sanitizes the HTML. -->
                <!-- New words fade in as they stream. -->
                <!-- Visuals the model made sit between pieces of text, each in its sealed frame. -->
                {#each splitVisuals(message.text) as part, p (p)}
                  {#if 'visual' in part}
                    <Visual id={part.visual} live={message.status === 'streaming'} />
                  {:else}
                    <div
                      class="text markdown"
                      use:streamFade={{ html: renderMarkdown(part.text, citable(index)), live: message.status === 'streaming' }}
                    ></div>
                  {/if}
                {/each}
              {/if}
            {:else if message.text}
              <!-- What the reader typed stays plain text, with only its maths typeset. -->
              <span class="text markdown typed">{@html renderMaths(message.text)}</span>
            {/if}
            {#if message.pending}
              <PendingCard pending={message.pending} />
            {/if}
            {#if message.quiz}
              <QuizCard
                quiz={message.quiz}
                docs={citable(index)}
                onpick={(question, choice) => workspace.answerQuiz(topic.id, message.id, question, choice)}
                ontype={(question, text) => workspace.typeQuiz(topic.id, message.id, question, text)}
                onhint={(question) => workspace.showQuizHint(topic.id, message.id, question)}
                onopen={(question) => (message.openCard = question)}
              />
            {/if}
            {#if message.hints?.items.length}
              <HintDeck
                hints={message.hints}
                docs={citable(index)}
                onreveal={() => workspace.revealHint(topic.id, message.id)}
                onopen={(card) => (message.openCard = card)}
              />
            {/if}
          </div>
          {#if message.role === 'assistant' && message.status === 'error' && index === chat.messages.length - 1}
            <div class="message-actions last">
              <button type="button" class="retry" onclick={() => retry(message.id)}>Try again</button>
            </div>
          {/if}
          {#if message.role === 'assistant' && message.status === 'done'}
            <div class="message-actions" class:last={index === chat.messages.length - 1}>
              <button
                type="button"
                class="icon-button small"
                aria-label="Branch from this answer"
                title="Branch: continue in a new chat from this answer"
                onclick={() => split(message.id)}
              >
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <circle cx="5" cy="12" r="2" /><circle cx="19" cy="6" r="2" /><circle cx="19" cy="18" r="2" />
                <path d="M7 12h3c3 0 3-6 7-6M10 12c3 0 3 6 7 6" />
                </svg>
              </button>
              {#if onflashcards}
                <button
                  type="button"
                  class="icon-button small"
                  aria-label="Make flashcards from this discussion"
                  title="Make flashcards from the discussion up to this answer"
                  onclick={() => onflashcards(chat.id, message.id)}
                >
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d={FLASHCARD_ICON} /></svg>
                </button>
              {/if}
            </div>
          {/if}
          {#if chat.branch && index === chat.branch.at - 1}
            {@const original = topic.chats.find((c) => c.id === chat.branch?.from && c.messages.length)}
            <!-- Where a branch leaves its original: what is above came from there. -->
            <div class="branch-divider" role="separator">
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <circle cx="5" cy="12" r="2" /><circle cx="19" cy="6" r="2" /><circle cx="19" cy="18" r="2" />
                <path d="M7 12h3c3 0 3-6 7-6M10 12c3 0 3 6 7 6" />
              </svg>
              <span>
                From
                {#if original}
                  <button type="button" class="link" onclick={() => openChat(original.id)}
                    >{chatTitle(original)}</button
                  >
                {:else}
                  deleted chat
                {/if}
              </span>
            </div>
          {/if}
        {:else}
          <p class="hint">
            Ask about anything in {topic.name}. Every PDF in this topic is part of the context, and the chat stays here
            when you switch tabs.
          </p>
        {/each}
      </div>

      {#if reply}
        <!-- Keeps the selection when pressed, so the click quotes what is selected. -->
        <button
          type="button"
          class="reply"
          style:left={`${reply.x}px`}
          style:top={`${reply.y}px`}
          title="Ask about the selected part of the answer"
          onpointerdown={(e) => e.preventDefault()}
          onmousedown={(e) => e.preventDefault()}
          onclick={replyToSelection}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 10l-5 5 5 5" /><path d="M20 4v7a4 4 0 0 1-4 4H4" /></svg>
          Reply
        </button>
      {/if}

      {#if indexingCount}
        <p class="indexing" role="status">
          Indexing {indexingCount === 1 ? '1 PDF' : `${indexingCount} PDFs`}. You can already ask about the open page;
          the rest of the topic becomes searchable as indexing finishes.
        </p>
      {/if}

      <form
        class="composer"
        class:socratic={chat.mode === 'socratic'}
        onsubmit={send}
        ondragover={(e) => {
          if (e.dataTransfer?.types.includes('Files')) e.preventDefault()
        }}
        ondrop={onComposerDrop}
      >
        {#if topic.images?.length}
          <div class="pasted" aria-label="Images attached to your question">
            {#each topic.images as image (image.id)}
              <div class="pasted-image">
                <button type="button" class="show" aria-label="Show the image" onclick={() => (preview = fullImage(image))}>
                  <img src={image.thumbnail} alt="Pasted" />
                </button>
                <button
                  type="button"
                  class="remove"
                  aria-label="Remove the image"
                  onclick={() => workspace.removeImage(topic.id, image.id)}>×</button
                >
              </div>
            {/each}
          </div>
        {/if}
        {#if topic.context}
          {@const context = topic.context}
          <div class="attached" aria-label="Attached to your question">
            <button type="button" class="chip" onclick={() => onreveal?.(context)}>
              {#if context.thumbnail}<img src={context.thumbnail} alt="" />{/if}
              <span class="inline-maths">{@html chipHtml(context)}</span>
              {#if context.selection}<span class="quote">“{context.selection}”</span>{/if}
            </button>
            <button
              type="button"
              class="remove"
              aria-label="Remove from your question"
              onclick={() => workspace.clearContext(topic.id)}>×</button
            >
          </div>
        {/if}
        {#if topic.quote}
          <div class="attached" aria-label="Replying to">
            <blockquote class="quoted markdown">{@html renderMaths(topic.quote, { inline: true })}</blockquote>
            <button
              type="button"
              class="remove"
              aria-label="Remove the quote"
              onclick={() => workspace.clearQuote(topic.id)}>×</button
            >
          </div>
        {/if}
        <div class="input">
          <textarea
            bind:this={composer}
            bind:value={topic.draft}
            aria-label="Ask a question"
            placeholder={placeholder(topic, chat)}
            rows="1"
            onkeydown={onComposerKeydown}
            onpaste={onComposerPaste}
          ></textarea>
          <div class="controls">
            {#if workspace.isAnswering(topic.id)}
              <!-- Stopping takes the question back into the box, so nothing of it stays in the chat. -->
              <button
                type="button"
                class="send stop"
                aria-label="Stop answering"
                onclick={() => {
                  workspace.stop(topic.id)
                  composer?.focus()
                }}
              >
                <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
              </button>
            {:else}
              <button
                type="submit"
                class="send"
                aria-label="Send"
                disabled={!workspace.canSend(topic.id)}
              >
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 10l-5 5 5 5" /><path d="M20 4v7a4 4 0 0 1-4 4H4" /></svg>
              </button>
            {/if}
          </div>
        </div>
      </form>
      <!-- Below the box, so it never takes room from the question's lines. -->
      <div class="below">
        <div class="mode" style:--dropdown-color={chat.mode === 'normal' ? undefined : `var(--${chat.mode})`}>
          <Dropdown
            label="Mode"
            value={chat.mode}
            options={MODES}
            onchange={(mode) => workspace.setMode(topic.id, mode)}
            onpicked={focus}
          />
        </div>
        <div class="answer-settings">
          <Dropdown
            label="Model"
            value={settings.model}
            options={MODELS.map((m) => ({ value: m.id, label: m.name, title: m.hint }))}
            onchange={(id) => setModel(id)}
            onpicked={focus}
            align="right"
          />
          <Dropdown
            label="Effort"
            value={settings.effort}
            options={EFFORTS.map((e) => ({ value: e.id, label: e.name, title: e.hint }))}
            onchange={(id) => setEffort(id)}
            onpicked={focus}
            align="right"
            plain
          />
        </div>
      </div>
    {:else}
      <p class="hint">Open a PDF to start a chat about it.</p>
    {/if}
  </div>
</aside>

{#if topic}
  <CitationCard {workspace} hover={citeHover} cites={hoveredCites} docIds={topic.docIds} sections={citeSections} onopen={openCite} />
{/if}

<style>
  /* In the layout (not floating), so the PDF narrows and nothing is covered. */
  .chat-panel {
    position: relative;
    display: flex;
    /* Anchored to the right edge, so the panel is revealed from the right and its top right
       corner (the close button) is there from the first frame. */
    justify-content: flex-end;
    flex-shrink: 0;
    width: 0;
    height: 100vh;
    overflow: hidden;
    background: var(--chat-bg);
    border-left: 1px solid transparent;
    transition:
      width 0.2s ease,
      border-color 0.2s;
  }
  .chat-panel.open {
    width: var(--width);
    border-left-color: var(--border);
  }

  /* No animation while dragging, so the edge follows the pointer. */
  .chat-panel.resizing {
    transition: none;
    user-select: none;
  }

  /* A thin strip on the left edge, highlighted when hovered or dragged. */
  .resize-handle {
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    width: 6px;
    z-index: 1;
    cursor: col-resize;
    touch-action: none;
  }
  .resize-handle:hover,
  .resize-handle:focus-visible,
  .resizing .resize-handle {
    background: var(--accent);
    opacity: 0.5;
    outline: none;
  }

  /* Fixed width while the outer box animates, so the text does not reflow as it slides. */
  .inner {
    flex-shrink: 0;
    width: var(--width);
    height: 100%;
    box-sizing: border-box;
    display: flex;
    flex-direction: column;
    padding: 0 0.75rem 0.75rem;
    gap: 0.5rem;
  }

  @media (prefers-reduced-motion: reduce) {
    .chat-panel {
      transition: none;
    }
  }

  /* On narrow windows the PDF would get too thin, so the panel covers it instead. */
  @media (max-width: 48rem) {
    .chat-panel {
      position: fixed;
      top: 0;
      right: 0;
      z-index: 10;
      box-shadow: -4px 0 16px rgb(0 0 0 / 0.15);
    }
    .chat-panel:not(.open) {
      box-shadow: none;
    }
    .chat-panel.open,
    .inner {
      width: min(var(--width), 100vw);
    }
  }

  /* As tall as the tab row beside it, so the two bottom borders line up. */
  .top {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    height: var(--bar-height);
    margin: 0 -0.75rem;
    padding: 0 0.5rem 0 0.75rem;
    border-bottom: 1px solid var(--border);
  }

  .spacer {
    flex: 1;
  }

  .actions {
    display: flex;
    align-items: center;
    gap: 0.25rem;
    flex-shrink: 0;
  }

  .new-chat {
    height: 1.75rem;
    padding: 0 0.75rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    color: inherit;
    font: inherit;
    font-size: 0.9rem;
    cursor: pointer;
  }
  .new-chat:hover:not(:disabled) {
    background: var(--hover);
  }
  .new-chat:disabled {
    color: var(--muted);
    cursor: default;
  }

  .messages {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    /* Nothing in an answer may make the whole log scroll sideways; wide maths scrolls in its own block. */
    overflow-x: hidden;
    display: flex;
    flex-direction: column;
    gap: var(--message-gap);
    /* Room for the branch button under the newest answer, which hangs below it. */
    padding-bottom: 1.75rem;
    --message-gap: 1rem;
  }

  .message {
    padding: 0.5rem 0.75rem;
    border-radius: 0.5rem;
    overflow-wrap: anywhere;
  }
  .text {
    white-space: pre-wrap;
  }
  .text.markdown {
    white-space: normal;
  }
  .text.markdown.typed {
    white-space: pre-wrap;
  }
  /* Roomier reading text, close to the Claude app: taller lines and a full blank line between paragraphs. */
  .message .text {
    line-height: 1.65;
  }
  .markdown :global(:first-child) {
    margin-top: 0;
  }
  .markdown :global(:last-child) {
    margin-bottom: 0;
  }
  .markdown :global(p),
  .markdown :global(ul),
  .markdown :global(ol),
  .markdown :global(pre),
  .markdown :global(table),
  .markdown :global(blockquote) {
    margin: 0 0 1em;
  }
  .markdown :global(ul),
  .markdown :global(ol) {
    padding-left: 1.4em;
  }
  .markdown :global(li + li) {
    margin-top: 0.35em;
  }
  .markdown :global(h1),
  .markdown :global(h2),
  .markdown :global(h3),
  .markdown :global(h4) {
    font-size: 1.05em;
    font-weight: 600;
    line-height: 1.35;
    margin: 1.4em 0 0.5em;
  }
  .markdown :global(h1),
  .markdown :global(h2) {
    font-size: 1.15em;
  }
  .markdown :global(code) {
    font-size: 0.9em;
    padding: 0.1em 0.3em;
    border-radius: 0.25rem;
    background: var(--hover);
  }
  .markdown :global(pre) {
    padding: 0.5em 0.75em;
    border-radius: 0.375rem;
    background: var(--hover);
    overflow-x: auto;
  }
  .markdown :global(pre code) {
    padding: 0;
    background: none;
  }
  .markdown :global(blockquote) {
    padding-left: 0.75em;
    border-left: 3px solid var(--border);
    color: var(--muted);
  }
  .markdown :global(table) {
    border-collapse: collapse;
    display: block;
    overflow-x: auto;
  }
  .markdown :global(th),
  .markdown :global(td) {
    border: 1px solid var(--border);
    padding: 0.25em 0.5em;
  }
  .markdown :global(a) {
    color: var(--accent);
  }
  /* A citation reads like a link and shows its page in the PDF. */
  .markdown :global(.citation) {
    text-decoration: underline;
    text-decoration-style: dotted;
    text-underline-offset: 0.15em;
    cursor: pointer;
  }
  .markdown :global(.citation:hover) {
    text-decoration-style: solid;
  }
  /* A citation in parentheses is a small book icon after the claim; its card names the source. */
  .messages :global(.cite-icon) {
    border: none;
    background: none;
    font: inherit;
    cursor: pointer;
    position: relative;
    display: inline-block;
    margin-left: 0.2em;
    padding: 0 0.1em;
    border-radius: 0.25em;
    color: var(--muted);
    text-decoration: none;
    line-height: 1;
    vertical-align: -0.1em;
  }
  .messages :global(.cite-icon:hover),
  .messages :global(.cite-icon:focus-visible) {
    color: var(--accent);
    background: var(--hover);
  }
  .messages :global(.cite-book) {
    width: 0.95em;
    height: 0.95em;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.4;
    stroke-linejoin: round;
  }
  .markdown :global(.cite-keep) {
    white-space: nowrap;
  }
  /* The citation's text, hidden but kept for copying. */
  .markdown :global(.cite-copy) {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }
  /* Wide equations scroll sideways instead of overflowing the panel. */
  .markdown :global(.math-display) {
    overflow-x: auto;
    overflow-y: hidden;
    margin: 0 0 1em;
  }
  .markdown :global(.katex-display) {
    margin: 0.25em 0;
  }
  /* Keep inline maths like "n − 1" on one line. */
  .markdown :global(.katex) {
    font-size: 1.1em;
    white-space: nowrap;
  }
  .markdown :global(.math-long .katex) {
    white-space: normal;
  }
  /* $$…$$ written inside a sentence is a display formula too, so it scrolls the same way. */
  .markdown :global(span.math-display) {
    display: block;
  }

  .message.user {
    align-self: flex-end;
    max-width: 85%;
    background: var(--prompt-bg);
  }
  /* Answers have no box: they lie on the chat's background. */
  .message.assistant {
    padding: 0 0.25rem;
    border-radius: 0;
  }

  /* With no box, a Socratic answer is marked by a coloured line down its left, matching the question box's shade in that mode. */
  .message.socratic {
    padding-left: 0.75rem;
    box-shadow: inset 2px 0 0 var(--socratic);
  }
  /* A session or a quiz may start with nothing typed, so its message says what it is. */
  .session-start {
    display: block;
    margin-bottom: 0.375rem;
    color: var(--muted);
    font-size: 0.8rem;
  }

  .message.error {
    padding: 0.5rem 0.75rem;
    border: 1px solid #ffcecb;
    border-radius: 0.5rem;
    color: var(--error, #82071e);
    background: #ffebe9;
  }

  /* The folded summary of the model's thinking, a muted line above the answer. */
  .thought {
    margin: 0 0 0.375rem;
    color: var(--muted);
    font-size: 0.8rem;
  }
  .thought summary {
    display: inline-flex;
    align-items: center;
    gap: 0.2rem;
    padding: 0.1rem 0.3rem 0.1rem 0;
    border-radius: var(--radius);
    list-style: none;
    cursor: pointer;
    user-select: none;
  }
  .thought summary::-webkit-details-marker {
    display: none;
  }
  .thought summary:hover {
    color: CanvasText;
  }
  .thought summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .thought .chevron {
    width: 0.75rem;
    height: 0.75rem;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linecap: round;
    stroke-linejoin: round;
    transition: transform 0.15s;
  }
  .thought[open] .chevron {
    transform: rotate(90deg);
  }
  .thought-text {
    margin: 0.25rem 0 0.5rem;
    padding-left: 0.6rem;
    border-left: 2px solid var(--border);
    line-height: 1.45;
  }

  .steps {
    margin: 0 0 0.375rem;
    padding: 0;
    list-style: none;
    color: var(--muted);
    font-size: 0.8rem;
  }
  .steps li::before {
    content: '↳ ';
  }
  /* A code run is a fold like "Thought for 4s", so it lines up with it rather than with lookups. */
  .steps .code-step::before {
    content: none;
  }
  .code-step details {
    min-width: 0;
    flex: 1;
  }
  .code-step summary {
    display: inline-flex;
    align-items: center;
    gap: 0.2rem;
    padding: 0.1rem 0.3rem 0.1rem 0;
    border-radius: var(--radius);
    list-style: none;
    cursor: pointer;
    user-select: none;
  }
  .code-step summary::-webkit-details-marker {
    display: none;
  }
  .code-step summary:hover {
    color: CanvasText;
  }
  .code-step summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .code-step .chevron {
    width: 0.75rem;
    height: 0.75rem;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linecap: round;
    stroke-linejoin: round;
    transition: transform 0.15s;
  }
  .code-step details[open] .chevron {
    transform: rotate(90deg);
  }
  .code-step .code {
    max-height: 16rem;
    overflow: auto;
    margin: 0.375rem 0;
    padding: 0.5rem 0.625rem;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: CanvasText;
    font-size: 0.75rem;
    line-height: 1.45;
    white-space: pre;
  }
  .code-step .code.output {
    color: var(--muted);
  }
  /* Plots the model drew, in the answer where it made them; a click shows one at full size. */
  .markdown :global(img.plot) {
    display: block;
    max-width: 100%;
    max-height: 22rem;
    margin: 0.5rem auto;
    border-radius: 6px;
    background: #fff;
    cursor: zoom-in;
  }

  /* The part of an answer a question replies to, cut to three lines. */
  .quoted {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 3;
    line-clamp: 3;
    overflow: hidden;
    margin: 0 0 0.375rem;
    padding-left: 0.5rem;
    border-left: 3px solid var(--border);
    color: var(--muted);
    font-size: 0.85rem;
    white-space: pre-wrap;
  }
  .attached .quoted {
    flex: 1;
    margin: 0 0 0 0.25rem;
  }

  /* Under an answer, shown while it is hovered (always under the newest one). */
  /* Takes no height, so the gap after an answer is the same as after a question: the button hangs into
     that gap and beside the next question, which is right-aligned and so never under it. */
  .message-actions {
    position: relative;
    z-index: 1;
    height: 0;
    margin-top: calc(-1 * var(--message-gap));
    opacity: 0;
    transition: opacity 0.15s;
  }
  .message-actions.last,
  .message:hover + .message-actions,
  .message-actions:hover,
  .message-actions:focus-within {
    opacity: 1;
  }
  @media (hover: none) {
    .message-actions {
      opacity: 1;
    }
  }
  .message-actions .icon-button {
    position: absolute;
    top: 0.125rem;
    left: 0;
  }
  .message-actions .retry {
    position: absolute;
    top: 0.25rem;
    left: 0;
    padding: 0.125rem 0.5rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: none;
    color: var(--muted);
    font: inherit;
    font-size: 0.8rem;
    cursor: pointer;
  }
  .message-actions .retry:hover {
    background: var(--hover);
    color: inherit;
  }
  .message-actions .icon-button + .icon-button {
    left: 2rem;
  }
  .icon-button.small {
    width: 1.75rem;
    height: 1.75rem;
    color: var(--muted);
  }
  .icon-button.small:hover {
    color: inherit;
  }
  .icon-button.small svg {
    width: 1rem;
    height: 1rem;
  }

  /* ──── ⑂ From <original> ──── between what a branch copied and what was asked in it. */
  .branch-divider {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    margin: 0.25rem 0;
    color: var(--muted);
    font-size: 0.8rem;
  }
  .branch-divider::before,
  .branch-divider::after {
    content: '';
    flex: 1 0 1rem;
    border-top: 1px solid var(--border);
  }
  /* A long title is cut short with an ellipsis; "From" stays. */
  .branch-divider span {
    display: flex;
    gap: 0.25em;
    min-width: 0;
    max-width: 75%;
    white-space: nowrap;
  }
  /* Clear of the branch button hanging under the answer above. */
  .message-actions + .branch-divider {
    margin-top: 1rem;
  }
  .branch-divider svg {
    flex-shrink: 0;
    width: 0.9rem;
    height: 0.9rem;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .branch-divider .link {
    padding: 0;
    border: none;
    background: none;
    color: var(--accent);
    font: inherit;
    cursor: pointer;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .branch-divider .link:hover {
    text-decoration: underline;
  }

  /* Floats just above the selected text. */
  .reply {
    position: fixed;
    z-index: 20;
    transform: translate(-50%, calc(-100% - 6px));
    display: flex;
    align-items: center;
    gap: 0.3rem;
    padding: 0.25rem 0.6rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    color: inherit;
    font: inherit;
    font-size: 0.85rem;
    box-shadow: 0 2px 8px rgb(0 0 0 / 0.15);
    cursor: pointer;
  }
  .reply:hover {
    background: var(--hover);
  }
  .reply svg {
    width: 0.9rem;
    height: 0.9rem;
    fill: none;
    stroke: currentColor;
    stroke-width: 2.2;
    stroke-linecap: round;
    stroke-linejoin: round;
  }

  .indexing {
    margin: 0;
    color: var(--muted);
    font-size: 0.8rem;
  }

  /* Until the first words arrive the answer has no box, only its thinking line, which shimmers. */
  .message.waiting {
    background: none;
    border-color: transparent;
    box-shadow: none;
  }
  .thinking {
    color: var(--muted);
    background: linear-gradient(90deg, var(--muted) 35%, CanvasText 50%, var(--muted) 65%) 0 0 / 300% 100%;
    background-clip: text;
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    animation: shimmer 1.6s linear infinite;
  }
  .markdown :global(.fresh) {
    animation: fade-in 400ms ease-out both;
  }
  @keyframes fade-in {
    from {
      opacity: 0;
    }
  }
  @keyframes shimmer {
    from {
      background-position: 100% 0;
    }
    to {
      background-position: 0 0;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .markdown :global(.fresh) {
      animation: none;
    }
    .thinking {
      animation: none;
      -webkit-text-fill-color: currentColor;
    }
  }

  .chip {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    min-width: 0;
    padding: 0.25rem;
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--surface);
    color: inherit;
    font: inherit;
    font-size: 0.85rem;
    text-align: left;
    cursor: pointer;
  }
  .chip:hover {
    background: var(--hover);
  }
  .chip img {
    flex-shrink: 0;
    width: 4rem;
    max-height: 3rem;
    object-fit: cover;
    object-position: center;
    border-radius: 0.25rem;
    border: 1px solid var(--border);
  }
  .chip > span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .chip .quote {
    color: var(--muted);
  }
  .chip.small {
    max-width: 100%;
    margin-bottom: 0.375rem;
    font-size: 0.8rem;
    white-space: normal;
  }
  .chip.small img {
    width: 3rem;
    max-height: 2.25rem;
  }

  /* Pasted images: thumbnails in a row, each with its × in the corner while in the box. */
  .pasted {
    display: flex;
    flex-wrap: wrap;
    gap: 0.375rem;
  }
  .pasted img {
    display: block;
    width: 3.5rem;
    height: 3.5rem;
    object-fit: cover;
    object-position: top left;
    border: 1px solid var(--border);
    border-radius: 0.25rem;
  }
  .pasted.small {
    margin-bottom: 0.375rem;
  }
  .pasted.small img {
    width: 4rem;
    height: 4rem;
  }
  .pasted-image {
    position: relative;
  }
  button.pasted-image,
  .pasted-image .show {
    display: block;
    padding: 0;
    border: none;
    background: none;
    cursor: zoom-in;
  }
  .pasted-image .remove {
    position: absolute;
    top: -0.4rem;
    right: -0.4rem;
    width: 1.1rem;
    height: 1.1rem;
    padding: 0;
    border: 1px solid var(--border);
    border-radius: 50%;
    background: var(--surface);
    font-size: 0.8rem;
    line-height: 1;
  }

  .attached {
    display: flex;
    align-items: center;
    gap: 0.25rem;
  }
  .attached .chip {
    flex: 1;
  }
  .remove {
    border: none;
    background: none;
    color: var(--muted);
    font: inherit;
    font-size: 1.1rem;
    padding: 0.25rem 0.5rem;
    border-radius: var(--radius);
    cursor: pointer;
  }
  .remove:hover {
    background: var(--hover);
  }

  .hint {
    margin: 0;
    color: var(--muted);
    font-size: 0.9rem;
  }

  /* One rounded box holding the attached spot, the question and its controls. */
  .composer {
    display: flex;
    flex-direction: column;
    gap: 0.375rem;
    padding: 0.375rem;
    border: 1px solid var(--border);
    border-radius: 0.75rem;
    background: var(--chat-input);
    transition:
      border-color 0.15s,
      box-shadow 0.15s;
  }
  .composer:focus-within {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 18%, transparent);
  }
  /* In Socratic mode the box takes that mode's colour, so the mode shows where you type. */
  .composer.socratic {
    border-color: color-mix(in srgb, var(--socratic) 45%, var(--border));
  }
  .composer.socratic:focus-within {
    border-color: var(--socratic);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--socratic) 22%, transparent);
  }

  .input {
    position: relative;
  }

  textarea {
    display: block;
    width: 100%;
    box-sizing: border-box;
    min-height: 2.25rem;
    max-height: 12rem;
    overflow-y: auto;
    resize: none;
    font: inherit;
    line-height: 1.4;
    /* Room for the send arrow at the right. */
    padding: 0.4rem 2.5rem 0.4rem 0.5rem;
    border: none;
    outline: none;
    background: none;
    color: inherit;
  }

  /* Pinned to the bottom right, so the arrow stays on the last line as the question grows. */
  .controls {
    position: absolute;
    right: 0;
    bottom: 0;
    display: flex;
    align-items: center;
  }

  /* A slim row under the box: the mode on the left, the model on the right, with as much room
     above it (the panel's gap) as below it (the panel's padding, less the negative margin). */
  .below {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: -0.25rem;
  }
  .answer-settings {
    display: flex;
    align-items: center;
    gap: 0.25rem;
  }


  .send {
    display: grid;
    place-items: center;
    width: 2rem;
    height: 2rem;
    padding: 0;
    border: none;
    border-radius: 50%;
    background: var(--accent);
    color: #fff;
    cursor: pointer;
    transition:
      background 0.15s,
      transform 0.1s;
  }
  .send:hover:not(:disabled) {
    background: color-mix(in srgb, var(--accent) 85%, #000);
  }
  .send:active:not(:disabled) {
    transform: scale(0.94);
  }
  .send:disabled {
    background: var(--hover);
    color: var(--muted);
    cursor: default;
  }
  .send svg {
    width: 1rem;
    height: 1rem;
    fill: none;
    stroke: currentColor;
    stroke-width: 2.2;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .stop svg {
    width: 0.8rem;
    height: 0.8rem;
    fill: currentColor;
    stroke: none;
  }
</style>
