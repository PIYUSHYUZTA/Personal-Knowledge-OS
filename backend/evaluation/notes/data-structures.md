# Stacks, queues and hash tables

A stack is last in, first out, like a pile of plates. Text editors keep your recent actions on a stack, so that undo can take them back one by one. Function calls use one as well, and a recursion without an end makes it overflow.

A queue is first in, first out, like people waiting for a bus. Printers and web servers use queues to handle jobs in the order in which they arrive.

A hash table turns a key into a position with a hash function and finds the value in constant time on average. When two keys end up at the same position, this is a collision. Chaining solves it with a small list at each position; open addressing looks for the next free one. Once the table is about 75% full, it moves to a bigger one.
