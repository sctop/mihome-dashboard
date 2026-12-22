import { describe, it, expect } from 'vitest'
import { buildQuery } from './client'

describe('buildQuery', () => {
  it('omits null, undefined, and empty values cleanly', () => {
    const q = buildQuery({
      start: '2026-12-22T00:00:00Z',
      home_id: null,
      room_id: undefined,
      empty: '',
      granularity: '1m',
      stacked: true,
    })
    expect(q).toBe('?start=2026-12-22T00%3A00%3A00Z&granularity=1m&stacked=true')
  })

  it('returns empty string when no params present', () => {
    expect(buildQuery({ a: null, b: '' })).toBe('')
  })
})
