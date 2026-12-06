import assert from 'node:assert/strict'
import test from 'node:test'
import { googleMapsSegments } from '../src/services/googleMaps.js'

test('roteiro no celular mantém a ordem, limita paradas intermediárias e retorna ao depósito', () => {
  const stops = Array.from({ length: 9 }, (_, i) => ({ address: `Rua São João, ${i + 1}` }))
  const segments = googleMapsSegments({ label: 'Depósito' }, stops)
  assert.equal(segments.length, 3)
  let last = 'Depósito'
  const visited = []
  for (const segment of segments) {
    const url = new URL(segment.url)
    assert.equal(url.hostname, 'www.google.com')
    assert.equal(url.searchParams.get('api'), '1')
    assert.equal(url.searchParams.get('origin'), last)
    const waypoints = url.searchParams.get('waypoints')?.split('|') || []
    assert.ok(waypoints.length <= 3)
    last = url.searchParams.get('destination')
    visited.push(...waypoints, last)
  }
  assert.deepEqual(visited, [...stops.map(stop => stop.address), 'Depósito'])
})
