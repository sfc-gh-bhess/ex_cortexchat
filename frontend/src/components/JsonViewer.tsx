import { useState } from 'react'

type JsonViewerProps = {
	data: any
}

export default function JsonViewer({ data }: JsonViewerProps) {
	return (
		<div style={{ fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace', fontSize: 13, lineHeight: 1.4 }}>
			<TreeNode value={data} depth={0} />
		</div>
	)
}

type TreeNodeProps = {
	name?: string
	value: any
	depth: number
}

function TreeNode({ name, value, depth }: TreeNodeProps) {
	const isArray = Array.isArray(value)
	const isObject = value && typeof value === 'object' && !isArray
	const isExpandable = isArray || isObject
	const [expanded, setExpanded] = useState(depth === 0)

	if (!isExpandable) {
		return (
			<div>
				{name !== undefined && <span style={{ color: '#555' }}>{name}: </span>}
				<Primitive value={value} />
			</div>
		)
	}

	const entries: [string, any][] = isArray
		? (value as any[]).map((v, i) => [String(i), v])
		: Object.entries(value as Record<string, any>)

	return (
		<div>
			<div onClick={() => setExpanded(!expanded)} style={{ cursor: 'pointer', userSelect: 'none' }}>
				<span style={{ display: 'inline-block', width: 12, textAlign: 'center', transform: expanded ? 'rotate(90deg)' : 'rotate(0deg)', transition: 'transform 0.1s' }}>▶</span>{' '}
				{name !== undefined && <span style={{ color: '#555' }}>{name}: </span>}
				<span style={{ color: '#999' }}>{isArray ? `Array(${(value as any[]).length})` : 'Object'}</span>
			</div>
			{expanded && (
				<div style={{ marginLeft: 16 }}>
					{entries.map(([k, v]) => (
						<TreeNode key={k} name={k} value={v} depth={depth + 1} />
					))}
				</div>
			)}
		</div>
	)
}

type PrimitiveProps = { value: any }

function Primitive({ value }: PrimitiveProps) {
	if (value === null) return <span style={{ color: '#999' }}>null</span>
	switch (typeof value) {
		case 'string':
			return <span style={{ color: '#0b7500' }}>&quot;{value}&quot;</span>
		case 'number':
			return <span style={{ color: '#1c00cf' }}>{String(value)}</span>
		case 'boolean':
			return <span style={{ color: '#aa0d91' }}>{String(value)}</span>
		case 'undefined':
			return <span style={{ color: '#999' }}>undefined</span>
		default:
			return <span>{String(value)}</span>
	}
} 