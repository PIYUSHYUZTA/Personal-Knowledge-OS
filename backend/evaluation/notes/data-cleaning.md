# Cleaning data with pandas

Missing values: if more than half of a column is empty, drop the column. Otherwise fill numbers with the median, because a few extreme values can pull the mean far away. For text, add a category called "unknown".

Outliers: anything more than 1.5 times the interquartile range above the third quartile or below the first deserves a look. It may be a typing error, or the most interesting row in the table.

Duplicates: `df.drop_duplicates()` removes repeated rows. Check first whether they are really the same event.

Leakage: compute scaling values and medians only on the training set and then apply them to the test set. Otherwise information from the test set slips into the model and the result looks better than it is.
