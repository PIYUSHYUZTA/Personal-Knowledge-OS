# Accuracy, precision and recall

Accuracy is misleading when one class is rare. If 1% of all payments are fraud, a model that never predicts fraud is 99% accurate and completely useless.

Precision answers this question: of all the cases the model flagged, how many were right? Recall answers another one: of all the cases it should have flagged, how many did it find? F1 is the harmonic mean of the two.

Aim for high recall when a missed case is costly, as in cancer screening. Aim for high precision when a false alarm is costly, as with a spam filter that hides real mail.
