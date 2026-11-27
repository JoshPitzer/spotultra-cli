QUESTION_STYLES = {"sql": SqlQuestions, "odata": ODataQuestions}


def questions_for(src, budget, opts=None):
    return QUESTION_STYLES[src["style"]](src, budget, opts)
