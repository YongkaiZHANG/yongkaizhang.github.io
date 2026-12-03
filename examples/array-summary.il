; Synthetic example. This script uses no layout database.
procedure(arraySummary(rows cols)
  let((count)
    count = rows * cols
    printf("Rows: %d  Columns: %d  Sites: %d\n" rows cols count)
    count
  )
)
arraySummary(6 8)
