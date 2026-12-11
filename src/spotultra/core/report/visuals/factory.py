from .cards import Cards
from .chrome import Chrome
from .controls import Controls
from .data import Data
from .slicers import Slicers


class VisualFactory(Chrome, Slicers, Cards, Controls, Data):
    pass
