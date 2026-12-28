# Sorting and searching

Binary search needs sorted data. It looks at the middle element and halves the range each time, so it finds one item among a million in about 20 steps.

Merge sort always takes n log n steps and is stable, which means that equal items keep their original order. It needs extra memory for the copies.

Quicksort is usually the fastest in practice and sorts in place. With bad pivots, for example the first element of a list that is already sorted, it drops to n squared steps. Choosing the pivot at random avoids this.

To get only the ten largest values, use a heap instead of sorting everything.
