FUNCTION_BLOCK FB_Ref
(* Reference block: one example of each basic LD element used in PLC_PRG. *)
VAR_INPUT
    xNO_In : BOOL;
    xNC_In : BOOL;
    xSet : BOOL;
    xReset : BOOL;
    xTimer_In : BOOL;
    rActual : REAL;
    rLimit : REAL;
    iSource : INT;
    xEdge_In : BOOL;
END_VAR

VAR_OUTPUT
    qNO_Out : BOOL;
    qNC_Out : BOOL;
    qLatch : BOOL;
    qTimer_Done : BOOL;
    qAbove : BOOL;
    iDest : INT;
    qEdge_Out : BOOL;
END_VAR

VAR
    tonRef : TON;
    trigRef : R_TRIG;
END_VAR
__BEGIN_IMPLEMENTATION('LD')
{
  "$type": "LadderDataModel",
  "Networks": [
    {
      "$type": "Network",
      "Id": "pacps001",
      "Title": "Normally open contact",
      "Comment": "Output is TRUE while the input is TRUE.",
      "Sequence": {
        "$type": "Sequence",
        "Elements": [
          {
            "$type": "Contact",
            "Operand": {
              "$type": "Operand",
              "Expression": "xNO_In"
            }
          },
          {
            "$type": "Coil",
            "Operand": {
              "$type": "Operand",
              "Expression": "qNO_Out"
            }
          }
        ]
      }
    },
    {
      "$type": "Network",
      "Id": "pacps002",
      "Title": "Normally closed contact",
      "Comment": "Output is TRUE while the input is FALSE (used for NC buttons and 'NOT' conditions).",
      "Sequence": {
        "$type": "Sequence",
        "Elements": [
          {
            "$type": "Contact",
            "Operand": {
              "$type": "Operand",
              "Expression": "xNC_In",
              "Modifier": {
                "$type": "Modifier",
                "Negation": true
              }
            }
          },
          {
            "$type": "Coil",
            "Operand": {
              "$type": "Operand",
              "Expression": "qNC_Out"
            }
          }
        ]
      }
    },
    {
      "$type": "Network",
      "Id": "pacps003",
      "Title": "Latch: set",
      "Comment": "Set coil: qLatch becomes TRUE and stays TRUE (used for step bits in PLC_PRG).",
      "Sequence": {
        "$type": "Sequence",
        "Elements": [
          {
            "$type": "Contact",
            "Operand": {
              "$type": "Operand",
              "Expression": "xSet"
            }
          },
          {
            "$type": "Coil",
            "Operand": {
              "$type": "Operand",
              "Expression": "qLatch",
              "Modifier": {
                "$type": "Modifier",
                "Storage": "Set"
              }
            }
          }
        ]
      }
    },
    {
      "$type": "Network",
      "Id": "pacps004",
      "Title": "Latch: reset (wins, evaluated last)",
      "Comment": "Reset coil: qLatch becomes FALSE. Being the later network, reset wins if both are TRUE.",
      "Sequence": {
        "$type": "Sequence",
        "Elements": [
          {
            "$type": "Contact",
            "Operand": {
              "$type": "Operand",
              "Expression": "xReset"
            }
          },
          {
            "$type": "Coil",
            "Operand": {
              "$type": "Operand",
              "Expression": "qLatch",
              "Modifier": {
                "$type": "Modifier",
                "Storage": "Reset"
              }
            }
          }
        ]
      }
    },
    {
      "$type": "Network",
      "Id": "pacps005",
      "Title": "On-delay timer 2 s",
      "Comment": "TON: Q goes TRUE when IN has been TRUE for PT; IN FALSE resets it.",
      "Sequence": {
        "$type": "Sequence",
        "Elements": [
          {
            "$type": "Contact",
            "Operand": {
              "$type": "Operand",
              "Expression": "xTimer_In"
            }
          },
          {
            "$type": "Block",
            "BlockType": "TON",
            "Instance": {
              "$type": "Operand",
              "Expression": "tonRef"
            },
            "CallType": 2,
            "Inputs": [
              {
                "$type": "Input",
                "Pin": {
                  "$type": "Pin",
                  "Name": "IN"
                },
                "Sequence": {
                  "$type": "Sequence"
                }
              },
              {
                "$type": "Input",
                "Pin": {
                  "$type": "Pin",
                  "Name": "PT"
                },
                "Sequence": {
                  "$type": "Sequence",
                  "Elements": [
                    {
                      "$type": "InVariable",
                      "Operand": {
                        "$type": "Operand",
                        "Expression": "T#2S"
                      }
                    }
                  ]
                }
              }
            ],
            "Outputs": [
              {
                "$type": "Output",
                "Pin": {
                  "$type": "Pin",
                  "Name": "Q"
                }
              }
            ],
            "En": false,
            "Eno": false
          },
          {
            "$type": "Coil",
            "Operand": {
              "$type": "Operand",
              "Expression": "qTimer_Done"
            }
          }
        ]
      }
    },
    {
      "$type": "Network",
      "Id": "pacps006",
      "Title": "Comparison",
      "Comment": "Compare box: output TRUE when rActual > rLimit.",
      "Sequence": {
        "$type": "Sequence",
        "Elements": [
          {
            "$type": "Block",
            "BlockType": "GT",
            "Inputs": [
              {
                "$type": "Input",
                "Pin": {
                  "$type": "Pin"
                },
                "Sequence": {
                  "$type": "Sequence",
                  "Elements": [
                    {
                      "$type": "InVariable",
                      "Operand": {
                        "$type": "Operand",
                        "Expression": "rActual"
                      }
                    }
                  ]
                }
              },
              {
                "$type": "Input",
                "Pin": {
                  "$type": "Pin"
                },
                "Sequence": {
                  "$type": "Sequence",
                  "Elements": [
                    {
                      "$type": "InVariable",
                      "Operand": {
                        "$type": "Operand",
                        "Expression": "rLimit"
                      }
                    }
                  ]
                }
              }
            ],
            "Outputs": [
              {
                "$type": "Output",
                "Pin": {
                  "$type": "Pin"
                }
              }
            ],
            "En": false,
            "Eno": false
          },
          {
            "$type": "Coil",
            "Operand": {
              "$type": "Operand",
              "Expression": "qAbove"
            }
          }
        ]
      }
    },
    {
      "$type": "Network",
      "Id": "pacps007",
      "Title": "Move",
      "Comment": "MOVE copies the input to the output whenever EN is TRUE.",
      "Sequence": {
        "$type": "Sequence",
        "Elements": [
          {
            "$type": "Contact",
            "Operand": {
              "$type": "Operand",
              "Expression": "TRUE"
            }
          },
          {
            "$type": "Block",
            "BlockType": "MOVE",
            "Inputs": [
              {
                "$type": "Input",
                "Pin": {
                  "$type": "Pin",
                  "Name": "EN"
                },
                "Sequence": {
                  "$type": "Sequence"
                }
              },
              {
                "$type": "Input",
                "Pin": {
                  "$type": "Pin"
                },
                "Sequence": {
                  "$type": "Sequence",
                  "Elements": [
                    {
                      "$type": "InVariable",
                      "Operand": {
                        "$type": "Operand",
                        "Expression": "iSource"
                      }
                    }
                  ]
                }
              }
            ],
            "Outputs": [
              {
                "$type": "Output",
                "Pin": {
                  "$type": "Pin",
                  "Name": "ENO"
                }
              },
              {
                "$type": "Output",
                "Pin": {
                  "$type": "Pin"
                },
                "OutVariable": {
                  "$type": "OutVariable",
                  "Operand": {
                    "$type": "Operand",
                    "Expression": "iDest"
                  }
                }
              }
            ],
            "En": true,
            "Eno": true
          }
        ]
      }
    },
    {
      "$type": "Network",
      "Id": "pacps008",
      "Title": "Rising edge",
      "Comment": "R_TRIG: Q is TRUE for one scan when CLK goes FALSE -> TRUE.",
      "Sequence": {
        "$type": "Sequence",
        "Elements": [
          {
            "$type": "Contact",
            "Operand": {
              "$type": "Operand",
              "Expression": "xEdge_In"
            }
          },
          {
            "$type": "Block",
            "BlockType": "R_TRIG",
            "Instance": {
              "$type": "Operand",
              "Expression": "trigRef"
            },
            "CallType": 2,
            "Inputs": [
              {
                "$type": "Input",
                "Pin": {
                  "$type": "Pin",
                  "Name": "CLK"
                },
                "Sequence": {
                  "$type": "Sequence"
                }
              }
            ],
            "Outputs": [
              {
                "$type": "Output",
                "Pin": {
                  "$type": "Pin",
                  "Name": "Q"
                }
              }
            ],
            "En": false,
            "Eno": false
          },
          {
            "$type": "Coil",
            "Operand": {
              "$type": "Operand",
              "Expression": "qEdge_Out"
            }
          }
        ]
      }
    }
  ]
}
__END_IMPLEMENTATION
END_FUNCTION_BLOCK
