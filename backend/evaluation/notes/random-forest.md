# Decision trees and random forests

A decision tree asks a series of yes-or-no questions. You can draw it on paper, so it is easy to explain to anyone. A single deep tree, however, reacts to every bit of noise.

A random forest trains hundreds of trees. Each one gets a random sample of the rows and may only use a random selection of columns at each split. In the end the forest lets them vote, and the individual mistakes cancel out.

Feature importance shows how much each column contributed to the decisions. Be careful with columns that carry the same information, because they share the credit.
