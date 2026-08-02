import { useEffect, useRef, useState } from 'react'

const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8000'
const TOKEN_KEY = 'ag_pa_token'

// ── JWT helpers (client-side only — no verification, just reading the payload) ─

function decodeJwtEmail(token) {
  try {
    // JWT is three base64url segments: header.payload.signature
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    return payload.sub ?? ''
  } catch {
    return ''
  }
}

function loadToken() {
  return localStorage.getItem(TOKEN_KEY) ?? ''
}

function saveToken(token) {
  localStorage.setItem(TOKEN_KEY, token)
}

function clearToken() {
  localStorage.removeItem(TOKEN_KEY)
}

// ── Authenticated fetch helper ──────────────────────────────────────────────

function authFetch(url, options = {}, token) {
  return fetch(url, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers ?? {}),
      Authorization: `Bearer ${token}`,
    },
  })
}

// ── Sub-components ────────────────────────────────────────────────────────────

function ToolCallList({ tools }) {
  const [open, setOpen] = useState(false)
  if (!tools || tools.length === 0) return null
  return (
    <div className="mt-2">
      <button
        onClick={() => setOpen(o => !o)}
        className="text-xs text-indigo-300 hover:text-indigo-100 flex items-center gap-1 transition-colors"
      >
        <span>{open ? '▾' : '▸'}</span>
        {tools.length} tool{tools.length > 1 ? 's' : ''} used
      </button>
      {open && (
        <div className="mt-1 space-y-1">
          {tools.map((t, i) => (
            <div key={i} className="text-xs bg-white/10 rounded px-2 py-1 font-mono">
              <span className="text-emerald-300">⚙ {t.tool}</span>
              <div className="text-white/60 mt-0.5 truncate">{t.result}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function ChatBubble({ from, text, tools }) {
  const isUser = from === 'user'
  return (
    <div className={`flex ${isUser ? 'justify-end' : 'justify-start'} mb-3`}>
      {!isUser && (
        <div className="w-7 h-7 rounded-full bg-indigo-500 flex items-center justify-center text-xs font-bold text-white mr-2 mt-1 shrink-0">
          AI
        </div>
      )}
      <div
        className={`max-w-[78%] rounded-2xl px-4 py-2.5 text-sm shadow-md ${
          isUser
            ? 'bg-indigo-600 text-white rounded-br-sm'
            : 'bg-white/15 backdrop-blur text-white rounded-bl-sm'
        }`}
      >
        <p className="whitespace-pre-wrap leading-relaxed">{text}</p>
        {!isUser && <ToolCallList tools={tools} />}
      </div>
      {isUser && (
        <div className="w-7 h-7 rounded-full bg-slate-500 flex items-center justify-center text-xs font-bold text-white ml-2 mt-1 shrink-0">
          You
        </div>
      )}
    </div>
  )
}

function TypingIndicator() {
  return (
    <div className="flex justify-start mb-3">
      <div className="w-7 h-7 rounded-full bg-indigo-500 flex items-center justify-center text-xs font-bold text-white mr-2 mt-1 shrink-0">
        AI
      </div>
      <div className="bg-white/15 backdrop-blur rounded-2xl rounded-bl-sm px-4 py-3 flex items-center gap-1.5">
        {[0, 1, 2].map(i => (
          <span
            key={i}
            className="w-1.5 h-1.5 bg-white/70 rounded-full animate-bounce"
            style={{ animationDelay: `${i * 0.15}s` }}
          />
        ))}
      </div>
    </div>
  )
}

const SYNC_LABELS = {
  idle: 'Sync My Data',
  indexing: 'Syncing…',
  done: '✓ Synced',
  error: '⚠ Sync Failed',
}

const SYNC_COLORS = {
  idle: 'bg-emerald-600 hover:bg-emerald-500',
  indexing: 'bg-amber-600 cursor-not-allowed',
  done: 'bg-emerald-800',
  error: 'bg-red-600 hover:bg-red-500',
}

// ── Main App ──────────────────────────────────────────────────────────────────

export default function App() {
  // JWT is the source of truth for authentication state
  const [token, setToken] = useState(() => loadToken())
  // email is derived from the JWT payload — never from user input
  const [email, setEmail] = useState(() => decodeJwtEmail(loadToken()))

  const [messages, setMessages] = useState([
    {
      from: 'assistant',
      text: "Hi! I'm your AI personal assistant powered by Ollama + Mistral.\n\n" +
        "Once you've logged in with Google, click 'Sync My Data' so I can learn about your emails, calendar, and docs. Then ask me anything!\n\n" +
        "Examples:\n• 'Schedule a meeting with Alice tomorrow at 3pm'\n• 'What emails did I get from Bob this week?'\n• 'Send an email to alice@example.com about the project update'",
      tools: [],
    },
  ])
  const [input, setInput] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [syncStatus, setSyncStatus] = useState('idle')
  // Multi-turn history sent to backend: [{role, content}]
  const [history, setHistory] = useState([])
  const bottomRef = useRef(null)
  const inputRef = useRef(null)
  const pollRef = useRef(null)

  // After Google OAuth redirect, the backend returns ?token=<jwt>
  // We store it in localStorage and clean the URL immediately.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const t = params.get('token')
    if (t) {
      saveToken(t)
      setToken(t)
      setEmail(decodeJwtEmail(t))
      // Remove the token from the browser URL bar — no sensitive data in history
      window.history.replaceState({}, '', '/')
    }
  }, [])

  // Auto-scroll to latest message
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isLoading])

  // Poll sync status while indexing — now authenticated via JWT
  useEffect(() => {
    if (syncStatus === 'indexing') {
      pollRef.current = setInterval(async () => {
        try {
          const res = await authFetch(`${BACKEND}/rag/status`, { method: 'GET' }, token)
          const data = await res.json()
          if (data.status !== 'indexing') {
            setSyncStatus(data.status.startsWith('error') ? 'error' : data.status)
            clearInterval(pollRef.current)
          }
        } catch {
          // network hiccup — keep polling
        }
      }, 1500)
    }
    return () => clearInterval(pollRef.current)
  }, [syncStatus, token])

  const login = async () => {
    const res = await fetch(`${BACKEND}/auth/google/login`)
    const data = await res.json()
    window.location.href = data.auth_url
  }

  const logout = () => {
    clearToken()
    setToken('')
    setEmail('')
    setHistory([])
    setSyncStatus('idle')
  }

  const sync = async () => {
    if (!token || syncStatus === 'indexing') return
    setSyncStatus('indexing')
    try {
      // No body needed — user identity comes from the JWT header
      await authFetch(`${BACKEND}/rag/index`, { method: 'POST' }, token)
    } catch {
      setSyncStatus('error')
    }
  }

  const send = async () => {
    const text = input.trim()
    if (!text || isLoading) return

    const userMsg = { from: 'user', text, tools: [] }
    setMessages(m => [...m, userMsg])
    setInput('')
    setIsLoading(true)

    const newHistory = [...history, { role: 'user', content: text }]

    try {
      // email is NOT in the body — the server reads it from the Authorization header
      const res = await authFetch(
        `${BACKEND}/chat`,
        {
          method: 'POST',
          body: JSON.stringify({ message: text, history }),
        },
        token,
      )

      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: 'Server error' }))
        // If the server returns 401, the JWT has expired — force re-login
        if (res.status === 401) {
          logout()
          throw new Error('Session expired. Please log in again.')
        }
        throw new Error(err.detail || 'Server error')
      }

      const data = await res.json()
      const assistantMsg = { from: 'assistant', text: data.reply, tools: data.tools_called || [] }
      setMessages(m => [...m, assistantMsg])

      setHistory([
        ...newHistory,
        { role: 'assistant', content: data.reply },
      ])
    } catch (err) {
      setMessages(m => [
        ...m,
        { from: 'assistant', text: `⚠️ ${err.message || 'Error contacting server.'}`, tools: [] },
      ])
    } finally {
      setIsLoading(false)
      inputRef.current?.focus()
    }
  }

  const handleKeyDown = e => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send()
    }
  }

  const isLoggedIn = Boolean(token && email)

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-900 via-indigo-950 to-slate-900 flex flex-col font-sans">

      {/* Header */}
      <header className="px-6 py-4 bg-white/5 backdrop-blur border-b border-white/10 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-indigo-500 flex items-center justify-center text-white font-bold text-sm">
            PA
          </div>
          <div>
            <h1 className="text-white font-semibold text-sm leading-none">Agentic Assistant</h1>
            <p className="text-white/40 text-xs mt-0.5">Ollama · Mistral · RAG</p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {isLoggedIn && (
            <>
              <span className="text-white/50 text-xs hidden sm:block">{email}</span>
              <button
                id="sync-btn"
                onClick={sync}
                disabled={syncStatus === 'indexing'}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium text-white transition-all ${SYNC_COLORS[syncStatus]}`}
              >
                {SYNC_LABELS[syncStatus]}
              </button>
            </>
          )}
          {isLoggedIn ? (
            <button
              id="logout-btn"
              onClick={logout}
              className="px-3 py-1.5 bg-white/10 hover:bg-white/20 text-white text-xs font-medium rounded-lg transition-all border border-white/20"
            >
              Sign Out
            </button>
          ) : (
            <button
              id="login-btn"
              onClick={login}
              className="px-3 py-1.5 bg-white/10 hover:bg-white/20 text-white text-xs font-medium rounded-lg transition-all border border-white/20"
            >
              Login with Google
            </button>
          )}
        </div>
      </header>

      {/* Chat area */}
      <main className="flex-1 container mx-auto max-w-3xl px-4 py-4 flex flex-col overflow-hidden">
        <div className="flex-1 overflow-y-auto pr-1 space-y-0" style={{ maxHeight: 'calc(100vh - 180px)' }}>
          {messages.map((m, i) => (
            <ChatBubble key={i} from={m.from} text={m.text} tools={m.tools} />
          ))}
          {isLoading && <TypingIndicator />}
          <div ref={bottomRef} />
        </div>

        {/* Input bar */}
        <div className="mt-4 flex gap-2 items-end">
          <div className="flex-1 bg-white/10 backdrop-blur border border-white/20 rounded-2xl px-4 py-2.5 focus-within:border-indigo-400 transition-colors">
            <textarea
              ref={inputRef}
              id="chat-input"
              rows={1}
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={isLoggedIn ? 'Ask me to create an event, send an email, search your data…' : 'Login with Google to start…'}
              disabled={!isLoggedIn || isLoading}
              className="w-full bg-transparent text-white text-sm placeholder-white/30 resize-none outline-none leading-relaxed"
              style={{ maxHeight: '120px' }}
            />
          </div>
          <button
            id="send-btn"
            onClick={send}
            disabled={!isLoggedIn || isLoading || !input.trim()}
            className="w-10 h-10 bg-indigo-600 hover:bg-indigo-500 disabled:bg-white/10 disabled:text-white/20 text-white rounded-xl flex items-center justify-center transition-all shrink-0"
          >
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor" className="w-4 h-4">
              <path d="M3.478 2.405a.75.75 0 00-.926.94l2.432 7.905H13.5a.75.75 0 010 1.5H4.984l-2.432 7.905a.75.75 0 00.926.94 60.519 60.519 0 0018.445-8.986.75.75 0 000-1.218A60.517 60.517 0 003.478 2.405z" />
            </svg>
          </button>
        </div>
        <p className="text-center text-white/20 text-xs mt-2">
          Press Enter to send · Shift+Enter for new line
        </p>
      </main>
    </div>
  )
}
