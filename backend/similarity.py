"""Normalized Levenshtein similarity, with an optional MIT-licensed accelerator."""
try:
    from rapidfuzz.distance.Levenshtein import normalized_similarity as similarity
except ImportError:
    def similarity(left: str, right: str) -> float:
        if left == right:
            return 1.0
        if not left or not right:
            return 0.0
        previous=list(range(len(right)+1))
        for i,a in enumerate(left,1):
            current=[i]
            for j,b in enumerate(right,1):
                current.append(min(previous[j]+1,current[j-1]+1,previous[j-1]+(a!=b)))
            previous=current
        return 1-previous[-1]/max(len(left),len(right))
