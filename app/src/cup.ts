// A ballot stores the selected entrant's index. Replaying the ballots also
// reconstructs automatic byes, so undo never has to repair a partial bracket.
export type Slot = number | null | undefined // null = bye, undefined = undecided
export type Match = {
  name: string
  left: Slot
  right: Slot
  winner: Slot
  loser: Slot
  number?: number
  from?: [string, string]
}
export type Round = {name: string; matches: Match[]}
export type Standing = {song: number; wins: number; out: string}

export function draw<T>(songs: T[]): T[] {
  const result = songs.slice()
  for (let i = result.length - 1; i > 0; --i) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[result[i], result[j]] = [result[j], result[i]]
  }
  return result
}

export function tournament(count: number, revival: boolean, votes: number[]) {
  if (!Number.isInteger(count) || count < 2 || count > 32) throw Error('参赛歌曲数量无效')
  const size = 2 ** Math.ceil(Math.log2(count))
  const revive = revival && count >= 4
  const rounds: Round[] = []
  const extra: Match[] = []
  const wins = Array<number>(count).fill(0)
  let current: Match | undefined
  let played = 0
  const total = count - 1 + (count >= 4 ? revive ? 3 : 1 : 0)

  function pair(name: string, left: Slot, right: Slot, from?: [string, string]): Match {
    const match: Match = {name, left, right, winner: undefined, loser: undefined, from}
    if (left === null || right === null) {
      match.winner = left ?? right
      match.loser = null
    } else if (left !== undefined && right !== undefined) {
      match.number = ++played
      if (played > votes.length) current ??= match
      else {
        const pick = votes[played - 1]
        if (pick !== left && pick !== right) throw Error('对战记录无效')
        match.winner = pick
        match.loser = pick === left ? right : left
        wins[pick]++
      }
    }
    return match
  }

  // Distribute byes across the bracket so they don't cluster in one half.
  let field: Slot[] = []
  const pairs = size / 2
  let next = pairs
  for (let i = 0; i < pairs; i++) {
    const filled = Math.ceil((i + 1) * (count - pairs) / pairs)
    field.push(i, next < pairs + filled ? next++ : null)
  }
  while (field.length > 2) {
    const name = field.length === 4 ? '半决赛' : field.length === 8 ? '四分之一决赛' : field.length + ' 强赛'
    const matches: Match[] = []
    for (let i = 0; i < field.length; i += 2) matches.push(pair(name, field[i], field[i + 1]))
    rounds.push({name, matches})
    field = matches.map(m => m.winner)
  }
  const semis = rounds.at(-1)?.matches
  const third = semis && pair(revive ? '复活赛' : '季军赛', semis[0].loser, semis[1].loser,
    ['半决赛 A 负方', '半决赛 B 负方'])
  if (third && count >= 4) extra.push(third)
  const top = pair(revive ? '胜者组决赛' : '决赛', field[0], field[1])
  rounds.push({name: top.name, matches: [top]})
  let final = top
  let challenger: Match | undefined
  if (revive && third) {
    challenger = pair('挑战赛', third.winner, top.loser, ['复活赛胜方', '胜者组决赛负方'])
    final = pair('总决赛', challenger.winner, top.winner, ['挑战赛胜方', '胜者组决赛胜方'])
    extra.push(challenger, final)
  }
  if (votes.length > total) throw Error('对战记录超出赛程')
  const standings: Standing[] = []
  function place(song: Slot, out: string) {
    if (typeof song === 'number') standings.push({song, wins: wins[song], out})
  }
  if (votes.length === total) {
    place(final.winner, '冠军')
    place(final.loser, '亚军')
    place(challenger ? challenger.loser : third?.winner, '季军')
    place(third?.loser, revive ? '复活赛止步' : '第四名')
    // Rank a round's eliminated songs by the final position of their opponent.
    for (const round of rounds.slice(0, -2).reverse()) {
      const rank = new Map(standings.map((entry, i) => [entry.song, i]))
      const matches = round.matches.slice().sort((a, b) => rank.get(a.winner!)! - rank.get(b.winner!)!)
      for (const match of matches) place(match.loser, round.name + '止步')
    }
  }
  return {rounds, extra, current, total, standings, revive}
}
export type Tournament = ReturnType<typeof tournament>
