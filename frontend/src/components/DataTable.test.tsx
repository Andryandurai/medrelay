import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { DataTable, type Column } from './DataTable'

type Row = { id: number; name: string; qty: number }
const ROWS: Row[] = [
  { id: 1, name: 'Beta', qty: 20 },
  { id: 2, name: 'Alpha', qty: 5 },
  { id: 3, name: 'Gamma', qty: 12 },
]
const COLUMNS: Column<Row>[] = [
  { key: 'name', header: 'Name', cell: (r) => r.name, sortValue: (r) => r.name },
  { key: 'qty', header: 'Quantity', cell: (r) => r.qty, sortValue: (r) => r.qty, align: 'right' },
]
const names = () =>
  screen
    .getAllByRole('row')
    .slice(1)
    .map((r) => within(r).getAllByRole('cell')[0].textContent)

describe('DataTable sorting and keyboard rows', () => {
  it('toggles aria-sort and the row order from the header button', async () => {
    const user = userEvent.setup()
    render(<DataTable columns={COLUMNS} rows={ROWS} rowKey={(r) => r.id} caption="Stock" />)
    const header = screen.getByRole('columnheader', { name: /Quantity/ })
    expect(header).toHaveAttribute('aria-sort', 'none')
    expect(names()).toEqual(['Beta', 'Alpha', 'Gamma'])

    await user.click(within(header).getByRole('button'))
    expect(header).toHaveAttribute('aria-sort', 'ascending')
    expect(names()).toEqual(['Alpha', 'Gamma', 'Beta'])

    await user.click(within(header).getByRole('button'))
    expect(header).toHaveAttribute('aria-sort', 'descending')
    expect(names()).toEqual(['Beta', 'Gamma', 'Alpha'])
  })

  it('activates a focused row with Enter', async () => {
    const user = userEvent.setup()
    const onRowClick = vi.fn()
    render(<DataTable columns={COLUMNS} rows={ROWS} rowKey={(r) => r.id} onRowClick={onRowClick} />)
    const row = screen.getAllByRole('row')[2]
    row.focus()
    await user.keyboard('{Enter}')
    expect(onRowClick).toHaveBeenCalledWith(ROWS[1])
  })
})
