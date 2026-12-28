# Gradient descent

Training lowers a loss function step by step. Compute the gradient, then move every weight a little in the opposite direction.

The learning rate sets the size of the step. If it is too high, the loss jumps around or even grows. If it is too low, training takes forever.

Mini-batches of 32 to 256 examples are the usual compromise between noisy single examples and slow passes over the whole data set.

Adam adapts the step size for each weight and is a sensible default. Plain SGD with momentum sometimes ends up slightly better, but it needs more tuning.
