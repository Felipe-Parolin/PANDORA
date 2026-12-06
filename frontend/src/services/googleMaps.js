const directions = 'https://www.google.com/maps/dir/'
const maxLegs = 4
const maxUrlLength = 2048

function destination(point) {
  if (point?.address?.trim()) return point.address.trim()
  if (Number.isFinite(point?.latitude) && Number.isFinite(point?.longitude)) {
    return `${point.latitude},${point.longitude}`
  }
  return point?.label?.trim() || ''
}

function makeUrl(origin, stops) {
  const params = new URLSearchParams({
    api: '1', origin, destination: stops.at(-1), travelmode: 'driving', dir_action: 'navigate',
  })
  if (stops.length > 1) params.set('waypoints', stops.slice(0, -1).join('|'))
  return `${directions}?${params}`
}

export function googleMapsSegments(origin, stops, { loop = true } = {}) {
  const depot = destination(origin)
  const visits = stops.map(destination)
  if (!depot || !visits.length || visits.some(visit => !visit)) return []
  const points = [depot, ...visits, ...(loop ? [depot] : [])]
  const segments = []
  for (let index = 0; index < points.length - 1;) {
    let end = Math.min(index + maxLegs, points.length - 1)
    let url = makeUrl(points[index], points.slice(index + 1, end + 1))
    while (url.length > maxUrlLength && end > index + 1) {
      end -= 1
      url = makeUrl(points[index], points.slice(index + 1, end + 1))
    }
    if (url.length > maxUrlLength) return []
    segments.push({ url, from: index, to: end })
    index = end
  }
  return segments
}
