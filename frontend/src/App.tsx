import { useEffect, useState, useMemo, useRef, useCallback } from 'react'
import { buildAuthorizeUrl, randomState } from './auth'
import { getSession, runChatStream, logout as apiLogout, fetchTranscript } from './api'
import { ChatMessage, Citation } from './types'

interface Session {
	authenticated: boolean
	session_token: string
	expires_at?: number
}

function classNames(...parts: Array<string | false | undefined>) {
	return parts.filter(Boolean).join(' ')
  }
  
  function DataTable({ data }: { data: any }) {
	// Accept either {columns, rows} or array of records
	const table = useMemo(() => {
	  if (!data) return null
	  if (Array.isArray(data?.records)) {
		const records: any[] = data.records
		if (records.length === 0) return { columns: [], rows: [] }
		const columns = Array.from(
		  records.reduce((set, r) => {
			Object.keys(r || {}).forEach((k) => set.add(k))
			return set
		  }, new Set<string>())
		)
		const rows = records.map((r: any) => columns.map((c: any) => r?.[c] ?? null))
		return { columns, rows }
	  }
	  if (Array.isArray(data?.rows) && Array.isArray(data?.columns)) {
		return { columns: data.columns, rows: data.rows }
	  }
	  // attempt to coerce generic array
	  if (Array.isArray(data)) {
		const records = data
		if (records.length === 0) return { columns: [], rows: [] }
		const columns = Array.from(
		  records.reduce((set: Set<string>, r: any) => {
			Object.keys(r || {}).forEach((k) => set.add(k))
			return set
		  }, new Set<string>())
		)
		const rows = records.map((r: any) => columns.map((c) => r?.[c] ?? null))
		return { columns, rows }
	  }
	  return null
	}, [data])
  
	if (!table) return null
  
	return (
	  <div className="table-wrapper">
		<table>
		  <thead>
			<tr>
			  {table.columns.map((c: any) => (
				<th key={c}>{c}</th>
			  ))}
			</tr>
		  </thead>
		  <tbody>
			{table.rows.map((row: any, i: any) => (
			  <tr key={i}>
				{row.map((cell: any, j: any) => (
				  <td key={j}>{String(cell)}</td>
				))}
			  </tr>
			))}
		  </tbody>
		</table>
	  </div>
	)
  }
  
export default function App() {
	const [session, setSession] = useState<Session>({ authenticated: false, session_token: '' })
	const [loading, setLoading] = useState<boolean>(true)

	useEffect(() => {
		const load = async () => {
			try {
				const s = await getSession()
				setSession({ authenticated: s.authenticated, session_token: s.session_token || '' })
			} finally {
				setLoading(false)
			}
		}
		load()
	}, [])

	const onLogin = () => {
		const state = randomState()
		localStorage.setItem('oauth_state', state)
		window.location.href = buildAuthorizeUrl({ state })
	}


	const [messages, setMessages] = useState<ChatMessage[]>([])
	const [input, setInput] = useState('')
	const [isLoading, setIsLoading] = useState(false)
	const [citations, setCitations] = useState<Citation[]>([])
	const [expanded, setExpanded] = useState<Record<string, boolean>>({})
	const [transcripts, setTranscripts] = useState<Record<string, string>>({})
	const [generatedSql, setGeneratedSql] = useState('')
	const [sqlResults, setSqlResults] = useState<any>(null)
	const [showDebug, setShowDebug] = useState(false)
	
	const messagesEndRef = useRef<HTMLDivElement | null>(null)

	const scrollToBottom = useCallback(() => {
	  messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
	}, [])
  
	const handleNewConversation = useCallback(() => {
	  setMessages([])
	  setCitations([])
	  setExpanded({})
	  setTranscripts({})
	  setGeneratedSql('')
	  setSqlResults(null)
	}, [])
  
	const handleSubmit = useCallback(async () => {
		const query = input.trim()
		if (!query) return
	
		setIsLoading(true)
		setInput('')
	
		const userMsg: ChatMessage = { role: 'user', content: [{ type: 'text', text: query }] }
		const nextMessages: ChatMessage[] = [...messages, userMsg]
		setMessages(nextMessages)
	
		try {
		  const aggregate = await runChatStream(
			session.session_token,
			nextMessages,
			1,
			(partial) => {
				if (partial.citations) setCitations(partial.citations)
				if (partial.sql !== undefined) setGeneratedSql(partial.sql || '')
				if (partial.sql_result !== undefined) setSqlResults(partial.sql_result)
				scrollToBottom()
			}
		  )
	
		  const cleanText = (aggregate.text || '')
			.replace(/【†/g, '[')
			.replace(/†】/g, ']')
	
		  setMessages((prev) => ([...prev, { role: 'assistant', content: [{ type: 'text', text: cleanText }] }]))
	
		  setCitations(aggregate.citations || [])
		  setGeneratedSql(aggregate.sql || '')
		  setSqlResults(aggregate.sql_result)
	
		} catch (err) {
		  const errorMessage: ChatMessage = { role: 'assistant', content: [{ type: 'text', text: 'Error processing your request.' }] }
		  setMessages((prev) => ([...prev, errorMessage]))
		} finally {
		  setIsLoading(false)
		  scrollToBottom()
		}
	  }, [input, messages, session.session_token, scrollToBottom])
	
	  const toggleExpand = useCallback(
		async (docId: string) => {
		  setExpanded((prev) => ({ ...prev, [docId]: !prev[docId] }))
		  if (!transcripts[docId]) {
			const text = await fetchTranscript(session.session_token, docId)
			setTranscripts((prev) => ({ ...prev, [docId]: text }))
		  }
		},
		[transcripts]
	  )

	const onLogout = async () => {
		await apiLogout()
		setSession({ authenticated: false, session_token: '' })
	}

	if (loading) return <div style={{ padding: 24 }}>Loading...</div>

	if (!session.authenticated) {
		return (
			<div style={{ padding: 24 }}>
				<h2>Welcome</h2>
				<p>You are not logged in.</p>
				<button onClick={onLogin}>Login with Identity Provider</button>
			</div>
		)
	}

	return (
		<div className="app">
		  <aside className="sidebar">
			<button className="primary" onClick={handleNewConversation}>New Conversation</button>
			<label className="debug-toggle">
			  <input type="checkbox" checked={showDebug} onChange={(e) => setShowDebug(e.target.checked)} />
			  <span>Show debug</span>
			</label>
		  </aside>
	
		  <main className="main">
			<h1>Intelligent Sales Assistant</h1>
			<div style={{ display: 'flex', gap: 8 }}>
				<button onClick={onLogout}>Logout</button>
			</div>
	
			<div className="messages">
			  {messages.map((m, idx) => (
				<div key={idx} className={classNames('message', m.role === 'user' ? 'user' : 'assistant')}>
				  <div className="bubble">
				  {/* {m.content[0].text.split('•').join('\n\n')} */}
				  {m.content[0].text}
				  </div>
				</div>
			  ))}
			  <div ref={messagesEndRef} />
			</div>
	
			<div className="composer">
			  <input
				value={input}
				placeholder="Would you like to learn?"
				onChange={(e) => setInput(e.target.value)}
				onKeyDown={(e) => {
				  if (e.key === 'Enter' && !e.shiftKey) {
					e.preventDefault()
					handleSubmit()
				  }
				}}
				disabled={isLoading}
			  />
			  <button className="primary" onClick={handleSubmit} disabled={isLoading || !input.trim()}>
				{isLoading ? 'Processing…' : 'Send'}
			  </button>
			</div>
	
			{citations.length > 0 && (
			  <div className="citations">
				<h3>Citations</h3>
				{citations.map((c) => (
				  <div key={c.doc_id} className="citation">
					<button className="link" onClick={() => toggleExpand(c.doc_id)}>
					  [{c.source_id}] {expanded[c.doc_id] ? 'Hide' : 'Show'} transcript
					</button>
					{expanded[c.doc_id] && (
					  <div className="transcript">
						{transcripts[c.doc_id] ?? 'Loading…'}
					  </div>
					)}
				  </div>
				))}
			  </div>
			)}
	
			{generatedSql && (
			  <div className="sql-block">
				<h3>Generated SQL</h3>
				<pre><code>{generatedSql}</code></pre>
			  </div>
			)}
	
			{sqlResults && (
			  <div className="results-block">
				<h3>Sales Metrics Report</h3>
				<DataTable data={sqlResults} />
			  </div>
			)}
	
			{showDebug && (
			  <div className="debug">
				<h3>Debug</h3>
				<pre>
				  <code>{JSON.stringify({ citations, generatedSql }, null, 2)}</code>
				</pre>
			  </div>
			)}
		  </main>
		</div>
	  )
	
} 