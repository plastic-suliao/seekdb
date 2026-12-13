"""S2.2 controls for historical replay and the S2.3 factorial experiment."""
from retrieval import Relevance, norm, ranking


class OldTokenizer(Relevance):
    literal_key = staticmethod(norm)

    def __init__(self, query, books, intent):
        super().__init__(query, books, dict(intent, core_text=intent['core']))

    @staticmethod
    def tokenize(text):
        value = norm(text)
        return [value[i:i+2] for i in range(len(value)-1)] or ([value] if value else [])


class WeakBonus(Relevance):
    @staticmethod
    def ranking(features):
        base, bonus, reason = ranking(features)
        if not bonus and (features.overlaps['topics'] or features.overlaps['summary']):
            bonus = .15
        return base, bonus, reason


class S22Relevance(OldTokenizer, WeakBonus):
    """Both original lexical settings."""


ARMS = {'A': S22Relevance, 'B': WeakBonus, 'C': OldTokenizer, 'D': Relevance}
