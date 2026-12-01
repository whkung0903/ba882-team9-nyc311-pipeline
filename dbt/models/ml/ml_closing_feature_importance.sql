-- Which features drive the closing-time prediction most (global SHAP-style
-- attribution). Handy for the write-up: "agency and complaint type explain most
-- of the variation in closing time".

-- depends_on: {{ ref('ml_closing_scores') }}

select
    feature,
    round(attribution, 4) as attribution,
    rank() over (order by attribution desc) as importance_rank
from ml.global_explain(model {{ ml_model_name('closing_time_model') }})
