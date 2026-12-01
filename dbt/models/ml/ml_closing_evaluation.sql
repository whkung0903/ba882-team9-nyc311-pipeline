-- Accuracy of the closing-time model on its 20% held-out split
-- (log scale: mean_absolute_error 0.7 ~ predictions typically off by ~2x).

-- depends_on: {{ ref('ml_closing_scores') }}

select
    current_timestamp() as evaluated_at,
    *
from ml.evaluate(model {{ ml_model_name('closing_time_model') }})
