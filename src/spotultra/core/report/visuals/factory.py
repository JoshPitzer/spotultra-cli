from .cards import Cards
from .chrome import Chrome
from .controls import Controls
from .data import Data
from .slicers import Slicers
from .styling import Styling


class VisualFactory(Chrome, Slicers, Cards, Controls, Data, Styling):
    pass
