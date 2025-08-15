export type Role = 'user' | 'assistant'

export interface ChatMessageContent {
  type: string
  text: string
}

export interface ChatMessage {
  role: Role
  content: ChatMessageContent[]
}

export interface Citation {
  source_id: string
  doc_id: string
}

export interface ChatAggregate {
  text: string
  sql: string
  citations: Citation[]
  sql_result: any
}
