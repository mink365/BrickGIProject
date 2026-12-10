#include "BrickGIDebugShowcase.h"

#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"
#include "Components/DirectionalLightComponent.h"
#include "Components/LightComponentBase.h"
#include "Components/PrimitiveComponent.h"
#include "Components/SkyLightComponent.h"
#include "Engine/DirectionalLight.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/SkyLight.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/FloatingPawnMovement.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "HAL/IConsoleManager.h"
#include "InputCoreTypes.h"
#include "Kismet/GameplayStatics.h"
#include "Styling/CoreStyle.h"
#include "Widgets/Input/SButton.h"
#include "Widgets/Input/SCheckBox.h"
#include "Widgets/Input/SComboBox.h"
#include "Widgets/Input/SSlider.h"
#include "Widgets/Layout/SBorder.h"
#include "Widgets/Layout/SBox.h"
#include "Widgets/Layout/SScrollBox.h"
#include "Widgets/SBoxPanel.h"
#include "Widgets/SCompoundWidget.h"
#include "Widgets/SOverlay.h"
#include "Widgets/SWeakWidget.h"
#include "Widgets/Text/STextBlock.h"

DEFINE_LOG_CATEGORY_STATIC(LogBrickGIShowcase, Log, All);

namespace
{
	const FName TagCaseDaylight(TEXT("Case_Daylight"));
	const FName TagCaseEmissiveMaterials(TEXT("Case_EmissiveMaterials"));
	const FName TagCaseAreaLight(TEXT("Case_AreaLight"));
	const FName TagCaseTeaserDragon(TEXT("Case_TeaserDragon"));
	const FName TagCaseTeaserTrio(TEXT("Case_TeaserTrio"));

	const FName TagCamEmissiveMaterials(TEXT("Cam_Case_EmissiveMaterials"));
	const FName TagCamAreaLight(TEXT("Cam_Case_AreaLight"));
	const FName TagCamTeaserDragon(TEXT("Cam_Case_TeaserDragon"));
	const FName TagCamTeaserTrio(TEXT("Cam_Case_TeaserTrio"));
	const FName TagShowcaseSkyDome(TEXT("ShowcaseSkyDome"));

	FString GetFriendlyActorName(const AActor* Actor)
	{
		if (!Actor)
		{
			return TEXT("None");
		}
#if WITH_EDITOR
		const FString Label = Actor->GetActorLabel();
		if (!Label.IsEmpty())
		{
			return Label;
		}
#endif
		return Actor->GetName();
	}
}

class SBrickGIDebugOverlay : public SCompoundWidget
{
public:
	SLATE_BEGIN_ARGS(SBrickGIDebugOverlay) {}
		SLATE_ARGUMENT(TWeakObjectPtr<ABrickGIDebugShowcase>, OwnerShowcase)
	SLATE_END_ARGS()

	void Construct(const FArguments& InArgs)
	{
		Owner = InArgs._OwnerShowcase;

		DebugViewOptions = {
			MakeShared<FString>(TEXT("0: Final Composite (最终合成)")),
			MakeShared<FString>(TEXT("1: Indirect GI Only (纯间接光)")),
			MakeShared<FString>(TEXT("2: Voxel 6-Face Lighting (体素光照)")),
			MakeShared<FString>(TEXT("3: Screen Probe Atlas (屏幕Probe)")),
			MakeShared<FString>(TEXT("4: Direct Only (仅直接光)")),
			MakeShared<FString>(TEXT("5: Voxel 6-Face Normals (体素法线)")),
			MakeShared<FString>(TEXT("6: HDDA Iters Heatmap (追踪热力图)")),
		};

		ProbeModeOptions = {
			MakeShared<FString>(TEXT("Scalar (各向同性标量)")),
			MakeShared<FString>(TEXT("L1 SH Directional (L1球谐方向)")),
			MakeShared<FString>(TEXT("Octa 8x8 Atlas (八面体方向图集)")),
			MakeShared<FString>(TEXT("Octa SH3 + Stochastic (Lumen优化)")),
		};

		TestCaseOptions = {
			MakeShared<FString>(TEXT("0: Daylight Sponza (默认日光神庙)")),
			MakeShared<FString>(TEXT("1: Emissive Materials (自发光多物体)")),
			MakeShared<FString>(TEXT("2: Emissive Area Light (自发光纹理面光)")),
			MakeShared<FString>(TEXT("3: Teaser: Jade Dragon (玉龙展示)")),
			MakeShared<FString>(TEXT("4: Teaser: Material Trio (金属/玉石/金佛)")),
		};

		CameraOptions.Reset();
		if (ABrickGIDebugShowcase* S = Owner.Get())
		{
			for (const FString& Label : S->GetCameraLabels())
			{
				CameraOptions.Add(MakeShared<FString>(Label));
			}
		}
		if (CameraOptions.IsEmpty())
		{
			CameraOptions.Add(MakeShared<FString>(TEXT("Free Fly (WASD)")));
		}

		// Initialize selected dropdown indices from current CVars
		int32 CurDebugView = Owner.IsValid() ? FMath::Clamp(Owner->GetCVarInt(TEXT("r.BrickGI.DebugView"), 0), 0, DebugViewOptions.Num() - 1) : 0;
		SelectedDebugView = DebugViewOptions[CurDebugView];

		int32 CurProbeMode = 0;
		if (Owner.IsValid())
		{
			const int32 Octa = Owner->GetCVarInt(TEXT("r.BrickGI.Octa"), 0);
			const int32 L1SH = Owner->GetCVarInt(TEXT("r.BrickGI.L1SH"), 1);
			const int32 Stoch = Owner->GetCVarInt(TEXT("r.BrickGI.OctaStochastic"), 0);
			if (Octa != 0)
			{
				CurProbeMode = (Stoch != 0) ? 3 : 2;
			}
			else if (L1SH != 0)
			{
				CurProbeMode = 1;
			}
		}
		SelectedProbeMode = ProbeModeOptions[CurProbeMode];
		SelectedTestCase = TestCaseOptions[0];
		SelectedCamera = CameraOptions[0];

		const FSlateBrush* WhiteBrush = FCoreStyle::Get().GetBrush(TEXT("WhiteBrush"));
		const FSlateFontInfo TitleFont = FCoreStyle::GetDefaultFontStyle("Bold", 11);
		const FSlateFontInfo SectionFont = FCoreStyle::GetDefaultFontStyle("Bold", 9);
		const FSlateFontInfo BodyFont = FCoreStyle::GetDefaultFontStyle("Regular", 9);
		const FSlateFontInfo HintFont = FCoreStyle::GetDefaultFontStyle("Regular", 8);

		auto MakeDropdownRow = [&](const FString& Label, TArray<TSharedPtr<FString>>& Options, TSharedPtr<FString>& SelectedItem, TFunction<void(int32)> OnSelect) -> TSharedRef<SWidget>
		{
			return SNew(SVerticalBox)
				+ SVerticalBox::Slot()
				.AutoHeight()
				.Padding(0.0f, 4.0f, 0.0f, 2.0f)
				[
					SNew(STextBlock)
					.Text(FText::FromString(Label))
					.Font(SectionFont)
					.ColorAndOpacity(FSlateColor(FLinearColor(0.75f, 0.85f, 1.0f, 1.0f)))
				]
				+ SVerticalBox::Slot()
				.AutoHeight()
				[
					SNew(SComboBox<TSharedPtr<FString>>)
					.OptionsSource(&Options)
					.InitiallySelectedItem(SelectedItem)
					.OnGenerateWidget_Lambda([BodyFont](TSharedPtr<FString> Item)
					{
						return SNew(STextBlock)
							.Text(FText::FromString(Item.IsValid() ? *Item : TEXT("")))
							.Font(BodyFont)
							.Margin(FMargin(6.0f, 3.0f));
					})
					.OnSelectionChanged_Lambda([&Options, &SelectedItem, OnSelect](TSharedPtr<FString> NewItem, ESelectInfo::Type SelectInfo)
					{
						if (!NewItem.IsValid())
						{
							return;
						}
						SelectedItem = NewItem;
						const int32 Idx = Options.IndexOfByKey(NewItem);
						if (Idx != INDEX_NONE && OnSelect)
						{
							OnSelect(Idx);
						}
					})
					[
						SNew(STextBlock)
						.Text_Lambda([&SelectedItem]()
						{
							return FText::FromString(SelectedItem.IsValid() ? *SelectedItem : TEXT("Select..."));
						})
						.Font(BodyFont)
						.ColorAndOpacity(FSlateColor(FLinearColor::White))
					]
				];
		};

		auto MakeCVarToggle = [&](const FString& Label, const TCHAR* CVarName) -> TSharedRef<SWidget>
		{
			FString NameCopy(CVarName);
			return SNew(SHorizontalBox)
				+ SHorizontalBox::Slot()
				.AutoWidth()
				.VAlign(VAlign_Center)
				[
					SNew(SCheckBox)
					.IsChecked_Lambda([this, NameCopy]()
					{
						if (ABrickGIDebugShowcase* S = Owner.Get())
						{
							return S->GetCVarInt(*NameCopy, 0) != 0 ? ECheckBoxState::Checked : ECheckBoxState::Unchecked;
						}
						return ECheckBoxState::Unchecked;
					})
					.OnCheckStateChanged_Lambda([this, NameCopy](ECheckBoxState NewState)
					{
						if (ABrickGIDebugShowcase* S = Owner.Get())
						{
							S->SetCVarInt(*NameCopy, NewState == ECheckBoxState::Checked ? 1 : 0);
						}
					})
				]
				+ SHorizontalBox::Slot()
				.FillWidth(1.0f)
				.VAlign(VAlign_Center)
				.Padding(6.0f, 1.0f, 0.0f, 1.0f)
				[
					SNew(STextBlock)
					.Text(FText::FromString(Label))
					.Font(BodyFont)
					.ColorAndOpacity(FSlateColor(FLinearColor(0.92f, 0.94f, 0.98f, 1.0f)))
				];
		};

		auto MakeFloatSlider = [&](const FString& Label, const TCHAR* CVarName, float MaxVal) -> TSharedRef<SWidget>
		{
			FString NameCopy(CVarName);
			return SNew(SVerticalBox)
				+ SVerticalBox::Slot()
				.AutoHeight()
				.Padding(0.0f, 3.0f, 0.0f, 1.0f)
				[
					SNew(STextBlock)
					.Text_Lambda([this, Label, NameCopy]()
					{
						const float Val = Owner.IsValid() ? Owner->GetCVarFloat(*NameCopy, 1.0f) : 1.0f;
						return FText::FromString(FString::Printf(TEXT("%s: %.2f"), *Label, Val));
					})
					.Font(BodyFont)
					.ColorAndOpacity(FSlateColor(FLinearColor(0.85f, 0.90f, 0.95f, 1.0f)))
				]
				+ SVerticalBox::Slot()
				.AutoHeight()
				[
					SNew(SSlider)
					.MinValue(0.0f)
					.MaxValue(MaxVal)
					.Value_Lambda([this, NameCopy]()
					{
						return Owner.IsValid() ? Owner->GetCVarFloat(*NameCopy, 1.0f) : 1.0f;
					})
					.OnValueChanged_Lambda([this, NameCopy](float NewVal)
					{
						if (ABrickGIDebugShowcase* S = Owner.Get())
						{
							S->SetCVarFloat(*NameCopy, NewVal);
						}
					})
				];
		};

		TSharedRef<SVerticalBox> BodyBox = SNew(SVerticalBox);

		// 1. Render Debug View Dropdown
		BodyBox->AddSlot().AutoHeight()
		[
			MakeDropdownRow(TEXT("Render Debug View (渲染调试图)"), DebugViewOptions, SelectedDebugView, [this](int32 Idx)
			{
				if (ABrickGIDebugShowcase* S = Owner.Get())
				{
					S->SetDebugView(Idx);
				}
			})
		];

		// 2. Probe / GI Mode Dropdown
		BodyBox->AddSlot().AutoHeight()
		[
			MakeDropdownRow(TEXT("Screen Probe Mode (Probe模式)"), ProbeModeOptions, SelectedProbeMode, [this](int32 Idx)
			{
				if (ABrickGIDebugShowcase* S = Owner.Get())
				{
					S->SetProbeMode(Idx);
				}
			})
		];

		// 3. Test Case Switcher Dropdown (when Sponza showcase is active)
		if (Owner.IsValid() && Owner->HasSponzaShowcase())
		{
			BodyBox->AddSlot().AutoHeight()
			[
				MakeDropdownRow(TEXT("Sponza Test Case (测试用例切换)"), TestCaseOptions, SelectedTestCase, [this](int32 Idx)
				{
					if (ABrickGIDebugShowcase* S = Owner.Get())
					{
						S->SetTestCase(Idx);
					}
				})
			];
		}

		// 4. Camera Preset Dropdown
		BodyBox->AddSlot().AutoHeight()
		[
			MakeDropdownRow(TEXT("Camera Viewpoint (视角预设)"), CameraOptions, SelectedCamera, [this](int32 Idx)
			{
				if (ABrickGIDebugShowcase* S = Owner.Get())
				{
					S->SelectCameraPreset(Idx);
				}
			})
		];

		// 5. Pipeline & Probe Toggles
		BodyBox->AddSlot().AutoHeight().Padding(0.0f, 8.0f, 0.0f, 2.0f)
		[
			SNew(STextBlock)
			.Text(FText::FromString(TEXT("GI & Probe Toggles (渲染与Probe开关)")))
			.Font(SectionFont)
			.ColorAndOpacity(FSlateColor(FLinearColor(0.75f, 0.85f, 1.0f, 1.0f)))
		];

		BodyBox->AddSlot().AutoHeight()[ MakeCVarToggle(TEXT("Enable BrickGI"), TEXT("r.BrickGI.Enable")) ];
		BodyBox->AddSlot().AutoHeight()[ MakeCVarToggle(TEXT("Multi-Bounce Radiosity"), TEXT("r.BrickGI.Radiosity")) ];
		BodyBox->AddSlot().AutoHeight()[ MakeCVarToggle(TEXT("Quarter-Rate Probes"), TEXT("r.BrickGI.QuarterRate")) ];
		BodyBox->AddSlot().AutoHeight()[ MakeCVarToggle(TEXT("Half-Res Upsample"), TEXT("r.BrickGI.HalfRes")) ];
		BodyBox->AddSlot().AutoHeight()[ MakeCVarToggle(TEXT("Adaptive Probes (+25%)"), TEXT("r.BrickGI.AdaptiveProbes")) ];
		BodyBox->AddSlot().AutoHeight()[ MakeCVarToggle(TEXT("HW 3-Axis Voxelize (材质自发光)"), TEXT("r.BrickGI.HwVoxelize")) ];
		BodyBox->AddSlot().AutoHeight()[ MakeCVarToggle(TEXT("Half Probe Rays (32 rays)"), TEXT("r.BrickGI.HalfProbeRays")) ];
		BodyBox->AddSlot().AutoHeight()[ MakeCVarToggle(TEXT("Composite FastPath (1-tap)"), TEXT("r.BrickGI.CompositeFastPath")) ];
		BodyBox->AddSlot().AutoHeight()[ MakeCVarToggle(TEXT("Composite SkyCull (Early-Z)"), TEXT("r.BrickGI.CompositeSkyCull")) ];

		// 5b. Dynamic Sun Control (Daylight / Teaser cases)
		BodyBox->AddSlot().AutoHeight().Padding(0.0f, 6.0f, 0.0f, 2.0f)
		[
			SNew(SHorizontalBox)
			+ SHorizontalBox::Slot()
			.AutoWidth()
			.VAlign(VAlign_Center)
			[
				SNew(SCheckBox)
				.IsChecked_Lambda([this]()
				{
					return (Owner.IsValid() && Owner->IsSunAnimated()) ? ECheckBoxState::Checked : ECheckBoxState::Unchecked;
				})
				.OnCheckStateChanged_Lambda([this](ECheckBoxState NewState)
				{
					if (ABrickGIDebugShowcase* S = Owner.Get())
					{
						S->SetSunAnimated(NewState == ECheckBoxState::Checked);
					}
				})
			]
			+ SHorizontalBox::Slot()
			.FillWidth(1.0f)
			.VAlign(VAlign_Center)
			.Padding(6.0f, 1.0f, 0.0f, 1.0f)
			[
				SNew(STextBlock)
				.Text(FText::FromString(TEXT("Animate Sun (太阳动态走动)")))
				.Font(BodyFont)
				.ColorAndOpacity(FSlateColor(FLinearColor(1.0f, 0.92f, 0.65f, 1.0f)))
			]
		];
		BodyBox->AddSlot().AutoHeight()
		[
			SNew(SVerticalBox)
			+ SVerticalBox::Slot()
			.AutoHeight()
			.Padding(0.0f, 2.0f, 0.0f, 1.0f)
			[
				SNew(STextBlock)
				.Text_Lambda([this]()
				{
					const float Spd = Owner.IsValid() ? Owner->GetSunOrbitSpeed() : 0.55f;
					return FText::FromString(FString::Printf(TEXT("Sun Orbit Speed (太阳速度): %.2f"), Spd));
				})
				.Font(BodyFont)
				.ColorAndOpacity(FSlateColor(FLinearColor(0.85f, 0.90f, 0.95f, 1.0f)))
			]
			+ SVerticalBox::Slot()
			.AutoHeight()
			[
				SNew(SSlider)
				.MinValue(0.05f)
				.MaxValue(3.0f)
				.Value_Lambda([this]()
				{
					return Owner.IsValid() ? Owner->GetSunOrbitSpeed() : 0.55f;
				})
				.OnValueChanged_Lambda([this](float NewVal)
				{
					if (ABrickGIDebugShowcase* S = Owner.Get())
					{
						S->SetSunOrbitSpeed(NewVal);
					}
				})
			]
		];

		// 6. Intensity Sliders
		BodyBox->AddSlot().AutoHeight().Padding(0.0f, 6.0f, 0.0f, 0.0f)
		[
			MakeFloatSlider(TEXT("Indirect Intensity"), TEXT("r.BrickGI.IndirectIntensity"), 4.0f)
		];
		BodyBox->AddSlot().AutoHeight()
		[
			MakeFloatSlider(TEXT("Sky Intensity"), TEXT("r.BrickGI.SkyIntensity"), 4.0f)
		];

		// 7. Action Buttons
		BodyBox->AddSlot().AutoHeight().Padding(0.0f, 8.0f, 0.0f, 2.0f)
		[
			SNew(SHorizontalBox)
			+ SHorizontalBox::Slot()
			.FillWidth(1.0f)
			.Padding(0.0f, 0.0f, 4.0f, 0.0f)
			[
				SNew(SButton)
				.HAlign(HAlign_Center)
				.OnClicked_Lambda([this]()
				{
					if (ABrickGIDebugShowcase* S = Owner.Get())
					{
						S->ResetVoxels();
					}
					return FReply::Handled();
				})
				[
					SNew(STextBlock).Text(FText::FromString(TEXT("Reset Voxels"))).Font(BodyFont)
				]
			]
			+ SHorizontalBox::Slot()
			.FillWidth(1.0f)
			.Padding(4.0f, 0.0f, 0.0f, 0.0f)
			[
				SNew(SButton)
				.HAlign(HAlign_Center)
				.OnClicked_Lambda([this]()
				{
					if (ABrickGIDebugShowcase* S = Owner.Get())
					{
						S->DumpStats();
					}
					return FReply::Handled();
				})
				[
					SNew(STextBlock).Text(FText::FromString(TEXT("Dump Stats"))).Font(BodyFont)
				]
			]
		];

		ChildSlot
		.HAlign(HAlign_Left)
		.VAlign(VAlign_Top)
		.Padding(FMargin(14.0f, 14.0f))
		[
			SNew(SBox)
			.WidthOverride(330.0f)
			.MaxDesiredHeight(720.0f)
			[
				SNew(SBorder)
				.BorderImage(WhiteBrush)
				.BorderBackgroundColor(FLinearColor(0.04f, 0.06f, 0.09f, 0.86f))
				.Padding(FMargin(10.0f, 8.0f))
				[
					SNew(SVerticalBox)
					// Header bar
					+ SVerticalBox::Slot()
					.AutoHeight()
					[
						SNew(SHorizontalBox)
						+ SHorizontalBox::Slot()
						.FillWidth(1.0f)
						.VAlign(VAlign_Center)
						[
							SNew(STextBlock)
							.Text(FText::FromString(TEXT("MobileBrickGI Debug Panel")))
							.Font(TitleFont)
							.ColorAndOpacity(FSlateColor(FLinearColor(0.95f, 0.98f, 1.0f, 1.0f)))
						]
						+ SHorizontalBox::Slot()
						.AutoWidth()
						.VAlign(VAlign_Center)
						[
							SNew(SButton)
							.OnClicked_Lambda([this]()
							{
								bCollapsed = !bCollapsed;
								return FReply::Handled();
							})
							[
								SNew(STextBlock)
								.Text_Lambda([this]() { return FText::FromString(bCollapsed ? TEXT(" + ") : TEXT(" - ")); })
								.Font(TitleFont)
							]
						]
					]
					// Hotkey hint
					+ SVerticalBox::Slot()
					.AutoHeight()
					.Padding(0.0f, 2.0f, 0.0f, 4.0f)
					[
						SNew(STextBlock)
						.Text_Lambda([this]()
						{
							const bool bUI = Owner.IsValid() ? Owner->IsCursorModeUI() : true;
							return FText::FromString(bUI
								? TEXT("[F1] 自由漫游视角 (WASD)  |  [F2] 隐藏面板")
								: TEXT("[F1] 显示鼠标操作菜单     |  [F2] 隐藏面板"));
						})
						.Font(HintFont)
						.ColorAndOpacity(FSlateColor(FLinearColor(0.62f, 0.72f, 0.82f, 1.0f)))
					]
					// Collapsible scrollable content
					+ SVerticalBox::Slot()
					.FillHeight(1.0f)
					[
						SNew(SScrollBox)
						.Visibility_Lambda([this]() { return bCollapsed ? EVisibility::Collapsed : EVisibility::Visible; })
						+ SScrollBox::Slot()
						[
							BodyBox
						]
					]
				]
			]
		];
	}

	void SyncCameraSelection(int32 CamIndex)
	{
		if (CameraOptions.IsValidIndex(CamIndex))
		{
			SelectedCamera = CameraOptions[CamIndex];
		}
	}

private:
	TWeakObjectPtr<ABrickGIDebugShowcase> Owner;
	bool bCollapsed = false;

	TArray<TSharedPtr<FString>> DebugViewOptions;
	TArray<TSharedPtr<FString>> ProbeModeOptions;
	TArray<TSharedPtr<FString>> TestCaseOptions;
	TArray<TSharedPtr<FString>> CameraOptions;

	TSharedPtr<FString> SelectedDebugView;
	TSharedPtr<FString> SelectedProbeMode;
	TSharedPtr<FString> SelectedTestCase;
	TSharedPtr<FString> SelectedCamera;
};

ABrickGIDebugShowcase::ABrickGIDebugShowcase()
{
	PrimaryActorTick.bCanEverTick = true;
	PrimaryActorTick.bStartWithTickEnabled = true;
}

void ABrickGIDebugShowcase::BeginPlay()
{
	Super::BeginPlay();

	ScanLevelActors();
	ConfigureFreeFlyPawn();

	if (bHasSponzaShowcase)
	{
		// Start cleanly in Case 0 (Daylight Sponza) with Sponza-calibrated voxel resolution
		SetCVarFloat(TEXT("r.BrickGI.VoxelSizeCm"), 25.0f);
		SetTestCase(0);
	}

	if (GEngine && GEngine->GameViewport)
	{
		DebugOverlayWidget = SNew(SBrickGIDebugOverlay).OwnerShowcase(this);
		ViewportContainer = SNew(SWeakWidget).PossiblyNullContent(DebugOverlayWidget.ToSharedRef());
		GEngine->GameViewport->AddViewportWidgetContent(ViewportContainer.ToSharedRef(), 100);
	}

	bCursorModeUI = true;
	ApplyInputMode();

	UE_LOG(LogBrickGIShowcase, Display, TEXT("BrickGI Debug UI initialized (SponzaShowcase=%d, Cameras=%d). Press F1 to toggle cursor, F2 to hide HUD."),
		bHasSponzaShowcase ? 1 : 0, LevelCameras.Num());
}

void ABrickGIDebugShowcase::EndPlay(const EEndPlayReason::Type EndPlayReason)
{
	if (GEngine && GEngine->GameViewport && ViewportContainer.IsValid())
	{
		GEngine->GameViewport->RemoveViewportWidgetContent(ViewportContainer.ToSharedRef());
	}
	ViewportContainer.Reset();
	DebugOverlayWidget.Reset();

	Super::EndPlay(EndPlayReason);
}

void ABrickGIDebugShowcase::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);

	if (!bPawnConfigured)
	{
		ConfigureFreeFlyPawn();
	}

	if (bAnimateSun)
	{
		SunOrbitTime += DeltaSeconds * SunOrbitSpeed;
		// Sweep sun angle across Sponza atrium roof so real-time BrickGI bounce shifts dramatically
		const float PitchDeg = -56.0f + 22.0f * FMath::Sin(SunOrbitTime * 0.7f);
		const float YawDeg   = -26.0f + 65.0f * FMath::Sin(SunOrbitTime * 0.45f);
		const FRotator NewRot(PitchDeg, YawDeg, 0.0f);

		if (UWorld* World = GetWorld())
		{
			for (TActorIterator<ADirectionalLight> It(World); It; ++It)
			{
				ADirectionalLight* Sun = *It;
				if (Sun && !Sun->IsHidden())
				{
					Sun->SetActorRotation(NewRot);
				}
			}
		}
	}

	if (APlayerController* PC = UGameplayStatics::GetPlayerController(GetWorld(), 0))
	{
		if (PC->WasInputKeyJustPressed(EKeys::F1))
		{
			ToggleCursorMode();
		}
		if (PC->WasInputKeyJustPressed(EKeys::F2))
		{
			ToggleOverlayVisible();
		}
	}
}

void ABrickGIDebugShowcase::ScanLevelActors()
{
	bHasSponzaShowcase = false;
	LevelCameras.Reset();
	CameraLabels.Reset();

	UWorld* World = GetWorld();
	if (!World)
	{
		return;
	}

	for (TActorIterator<AStaticMeshActor> It(World); It; ++It)
	{
		if (*It && (*It)->Tags.Contains(FName(TEXT("SponzaGeometry"))))
		{
			bHasSponzaShowcase = true;
			break;
		}
	}

	TArray<ACameraActor*> FoundCams;
	for (TActorIterator<ACameraActor> It(World); It; ++It)
	{
		if (*It)
		{
			FoundCams.Add(*It);
		}
	}

	FoundCams.Sort([](const ACameraActor& A, const ACameraActor& B)
	{
		return GetFriendlyActorName(&A) < GetFriendlyActorName(&B);
	});

	for (ACameraActor* Cam : FoundCams)
	{
		LevelCameras.Add(Cam);
		CameraLabels.Add(GetFriendlyActorName(Cam));
	}
	CameraLabels.Add(TEXT("Free Fly (WASD 自由漫游)"));
}

void ABrickGIDebugShowcase::ApplyInputMode()
{
	APlayerController* PC = UGameplayStatics::GetPlayerController(GetWorld(), 0);
	if (!PC)
	{
		return;
	}

	if (bCursorModeUI)
	{
		FInputModeGameAndUI Mode;
		Mode.SetLockMouseToViewportBehavior(EMouseLockMode::DoNotLock);
		Mode.SetHideCursorDuringCapture(false);
		PC->SetInputMode(Mode);
		PC->bShowMouseCursor = true;
	}
	else
	{
		FInputModeGameOnly Mode;
		PC->SetInputMode(Mode);
		PC->bShowMouseCursor = false;
	}
}

void ABrickGIDebugShowcase::ConfigureFreeFlyPawn()
{
	APlayerController* PC = UGameplayStatics::GetPlayerController(GetWorld(), 0);
	APawn* Pawn = PC ? PC->GetPawn() : nullptr;
	if (!Pawn)
	{
		return;
	}

	// Disable all collision on the free-fly spectator pawn so Sponza's glTF floor/columns never trap it
	Pawn->SetActorEnableCollision(false);
	TInlineComponentArray<UPrimitiveComponent*> PrimComps;
	Pawn->GetComponents(PrimComps);
	for (UPrimitiveComponent* Comp : PrimComps)
	{
		if (Comp)
		{
			Comp->SetCollisionEnabled(ECollisionEnabled::NoCollision);
			Comp->SetCollisionResponseToAllChannels(ECR_Ignore);
		}
	}

	if (UFloatingPawnMovement* MoveComp = Pawn->FindComponentByClass<UFloatingPawnMovement>())
	{
		MoveComp->MaxSpeed = 900.0f;
		MoveComp->Acceleration = 4000.0f;
		MoveComp->Deceleration = 6000.0f;
	}

	bPawnConfigured = true;
}

void ABrickGIDebugShowcase::ToggleCursorMode()
{
	bCursorModeUI = !bCursorModeUI;
	ApplyInputMode();
}

void ABrickGIDebugShowcase::ToggleOverlayVisible()
{
	bOverlayVisible = !bOverlayVisible;
	if (DebugOverlayWidget.IsValid())
	{
		DebugOverlayWidget->SetVisibility(bOverlayVisible ? EVisibility::Visible : EVisibility::Collapsed);
	}
}

void ABrickGIDebugShowcase::SetDebugView(int32 Mode)
{
	SetCVarInt(TEXT("r.BrickGI.DebugView"), FMath::Clamp(Mode, 0, 6));
}

void ABrickGIDebugShowcase::SetProbeMode(int32 ProbeModeIndex)
{
	switch (ProbeModeIndex)
	{
	case 0: // Scalar
		SetCVarInt(TEXT("r.BrickGI.L1SH"), 0);
		SetCVarInt(TEXT("r.BrickGI.Octa"), 0);
		break;
	case 1: // L1 SH
		SetCVarInt(TEXT("r.BrickGI.Octa"), 0);
		SetCVarInt(TEXT("r.BrickGI.L1SH"), 1);
		break;
	case 2: // Octa 8x8
		SetCVarInt(TEXT("r.BrickGI.L1SH"), 0);
		SetCVarInt(TEXT("r.BrickGI.Octa"), 1);
		SetCVarInt(TEXT("r.BrickGI.OctaSHConv"), 0);
		SetCVarInt(TEXT("r.BrickGI.OctaStochastic"), 0);
		break;
	case 3: // Octa SH3 + Stochastic
		SetCVarInt(TEXT("r.BrickGI.L1SH"), 0);
		SetCVarInt(TEXT("r.BrickGI.Octa"), 1);
		SetCVarInt(TEXT("r.BrickGI.OctaSHConv"), 1);
		SetCVarInt(TEXT("r.BrickGI.OctaStochastic"), 1);
		break;
	default:
		break;
	}
}

void ABrickGIDebugShowcase::SetActorGroupVisible(const FName& Tag, bool bVisible)
{
	UWorld* World = GetWorld();
	if (!World)
	{
		return;
	}

	for (TActorIterator<AActor> It(World); It; ++It)
	{
		AActor* Actor = *It;
		if (!Actor || !Actor->Tags.Contains(Tag))
		{
			continue;
		}
		Actor->SetActorHiddenInGame(!bVisible);
		Actor->SetActorEnableCollision(bVisible);

		TInlineComponentArray<UPrimitiveComponent*> PrimComps;
		Actor->GetComponents(PrimComps);
		for (UPrimitiveComponent* Comp : PrimComps)
		{
			if (Comp)
			{
				Comp->SetVisibility(bVisible, true);
			}
		}

		TInlineComponentArray<ULightComponentBase*> LightComps;
		Actor->GetComponents(LightComps);
		for (ULightComponentBase* LightComp : LightComps)
		{
			if (LightComp)
			{
				LightComp->SetVisibility(bVisible, true);
			}
		}
	}
}

void ABrickGIDebugShowcase::SetSponzaBaseLighting(bool bSunVisible, float SunIntensity, const FRotator& SunRot, float SkyIntensity)
{
	UWorld* World = GetWorld();
	if (!World)
	{
		return;
	}

	for (TActorIterator<ADirectionalLight> It(World); It; ++It)
	{
		ADirectionalLight* Sun = *It;
		if (!Sun)
		{
			continue;
		}
		Sun->SetActorHiddenInGame(!bSunVisible);
		if (UDirectionalLightComponent* Comp = Cast<UDirectionalLightComponent>(Sun->GetLightComponent()))
		{
			Comp->SetVisibility(bSunVisible);
			Comp->SetIntensity(SunIntensity);
			if (bSunVisible)
			{
				Sun->SetActorRotation(SunRot);
			}
		}
	}

	for (TActorIterator<ASkyLight> It(World); It; ++It)
	{
		ASkyLight* Sky = *It;
		if (!Sky)
		{
			continue;
		}
		if (USkyLightComponent* Comp = Sky->GetLightComponent())
		{
			Comp->SetVisibility(SkyIntensity > 0.0001f);
			Comp->SetIntensity(SkyIntensity);
		}
	}

	// Show pre-rendered Mobile-compatible SkyDome in daylight/teaser cases; hide in dark emissive night cases
	SetActorGroupVisible(TagShowcaseSkyDome, bSunVisible);
}

void ABrickGIDebugShowcase::MoveViewToCameraActor(ACameraActor* CamActor)
{
	if (!CamActor)
	{
		return;
	}

	APlayerController* PC = UGameplayStatics::GetPlayerController(GetWorld(), 0);
	if (!PC)
	{
		return;
	}

	ConfigureFreeFlyPawn();

	const FVector Loc = CamActor->GetActorLocation();
	FRotator Rot = CamActor->GetActorRotation();
	Rot.Roll = 0.0f;

	if (UCameraComponent* CamComp = CamActor->GetCameraComponent())
	{
		if (PC->PlayerCameraManager)
		{
			PC->PlayerCameraManager->SetFOV(CamComp->FieldOfView);
		}
	}

	if (APawn* Pawn = PC->GetPawn())
	{
		Pawn->SetActorLocationAndRotation(Loc, Rot, false, nullptr, ETeleportType::TeleportPhysics);
		PC->SetControlRotation(Rot);
		PC->SetViewTarget(Pawn);
	}
	else
	{
		PC->SetViewTarget(CamActor);
	}
}

void ABrickGIDebugShowcase::SetTestCase(int32 CaseIndex)
{
	ActiveTestCaseIndex = FMath::Clamp(CaseIndex, 0, 4);

	SetActorGroupVisible(TagCaseDaylight, ActiveTestCaseIndex == 0);
	SetActorGroupVisible(TagCaseEmissiveMaterials, ActiveTestCaseIndex == 1);
	SetActorGroupVisible(TagCaseAreaLight, ActiveTestCaseIndex == 2);
	SetActorGroupVisible(TagCaseTeaserDragon, ActiveTestCaseIndex == 3);
	SetActorGroupVisible(TagCaseTeaserTrio, ActiveTestCaseIndex == 4);

	FName TargetCamTag = NAME_None;
	switch (ActiveTestCaseIndex)
	{
	case 0: // Daylight Sponza
		SetSponzaBaseLighting(true, 12.0f, FRotator(-64.0f, -26.0f, 0.0f), 0.08f);
		SetCVarFloat(TEXT("r.BrickGI.SkyIntensity"), 2.5f);
		SetCVarFloat(TEXT("r.BrickGI.IndirectIntensity"), 1.6f);
		break;
	case 1: // Emissive Materials (Dark night hall lit by Bunny, Torus, Dragon, Teapot, Red gallery light)
		SetSponzaBaseLighting(false, 0.0f, FRotator(-64.0f, -26.0f, 0.0f), 0.004f);
		SetCVarFloat(TEXT("r.BrickGI.SkyIntensity"), 0.02f);
		SetCVarFloat(TEXT("r.BrickGI.IndirectIntensity"), 2.2f);
		TargetCamTag = TagCamEmissiveMaterials;
		break;
	case 2: // Emissive Area Light (Textured Mountain Landscape Screen)
		SetSponzaBaseLighting(false, 0.0f, FRotator(-64.0f, -26.0f, 0.0f), 0.004f);
		SetCVarFloat(TEXT("r.BrickGI.SkyIntensity"), 0.02f);
		SetCVarFloat(TEXT("r.BrickGI.IndirectIntensity"), 2.4f);
		SetCVarInt(TEXT("r.BrickGI.HwVoxelize"), 1); // Per-texel emissive texture voxelization!
		TargetCamTag = TagCamAreaLight;
		break;
	case 3: // Teaser: Jade Dragon
		SetSponzaBaseLighting(true, 9.5f, FRotator(-58.0f, -22.0f, 0.0f), 0.05f);
		SetCVarFloat(TEXT("r.BrickGI.SkyIntensity"), 1.6f);
		SetCVarFloat(TEXT("r.BrickGI.IndirectIntensity"), 1.8f);
		TargetCamTag = TagCamTeaserDragon;
		break;
	case 4: // Teaser: Material Trio
		SetSponzaBaseLighting(true, 8.5f, FRotator(-54.0f, -32.0f, 0.0f), 0.08f);
		SetCVarFloat(TEXT("r.BrickGI.SkyIntensity"), 1.6f);
		SetCVarFloat(TEXT("r.BrickGI.IndirectIntensity"), 1.8f);
		TargetCamTag = TagCamTeaserTrio;
		break;
	default:
		break;
	}

	// Snap to matching showcase camera if present
	int32 MatchedCamIdx = INDEX_NONE;
	if (!TargetCamTag.IsNone())
	{
		for (int32 i = 0; i < LevelCameras.Num(); ++i)
		{
			if (LevelCameras[i] && LevelCameras[i]->Tags.Contains(TargetCamTag))
			{
				MatchedCamIdx = i;
				break;
			}
		}
	}
	else if (LevelCameras.Num() > 0)
	{
		MatchedCamIdx = 0; // Cam_01_AtriumWide
	}

	if (MatchedCamIdx != INDEX_NONE)
	{
		SelectCameraPreset(MatchedCamIdx);
		if (DebugOverlayWidget.IsValid())
		{
			DebugOverlayWidget->SyncCameraSelection(MatchedCamIdx);
		}
	}

	// Force BrickGI re-voxelization so hidden/shown showcase geometry & emissives update immediately
	ResetVoxels();
	UE_LOG(LogBrickGIShowcase, Display, TEXT("Switched Sponza Showcase to Test Case %d"), ActiveTestCaseIndex);
}

void ABrickGIDebugShowcase::SelectCameraPreset(int32 CameraIndex)
{
	ActiveCameraIndex = CameraIndex;
	if (LevelCameras.IsValidIndex(CameraIndex) && LevelCameras[CameraIndex])
	{
		MoveViewToCameraActor(LevelCameras[CameraIndex]);
	}
	else
	{
		// Free Fly mode
		if (APlayerController* PC = UGameplayStatics::GetPlayerController(GetWorld(), 0))
		{
			if (APawn* Pawn = PC->GetPawn())
			{
				PC->SetViewTarget(Pawn);
			}
		}
	}
}

void ABrickGIDebugShowcase::ResetVoxels()
{
	SetCVarInt(TEXT("r.BrickGI.ForceReset"), 1);
}

void ABrickGIDebugShowcase::DumpStats()
{
	if (UWorld* World = GetWorld())
	{
		if (APlayerController* PC = UGameplayStatics::GetPlayerController(World, 0))
		{
			PC->ConsoleCommand(TEXT("BrickGI.DumpStats"), true);
		}
		else if (GEngine)
		{
			GEngine->Exec(World, TEXT("BrickGI.DumpStats"));
		}
	}
}

int32 ABrickGIDebugShowcase::GetCVarInt(const TCHAR* Name, int32 DefaultVal) const
{
	if (IConsoleVariable* Var = IConsoleManager::Get().FindConsoleVariable(Name))
	{
		return Var->GetInt();
	}
	return DefaultVal;
}

void ABrickGIDebugShowcase::SetCVarInt(const TCHAR* Name, int32 Value)
{
	if (IConsoleVariable* Var = IConsoleManager::Get().FindConsoleVariable(Name))
	{
		Var->Set(Value, ECVF_SetByCode);
	}
}

float ABrickGIDebugShowcase::GetCVarFloat(const TCHAR* Name, float DefaultVal) const
{
	if (IConsoleVariable* Var = IConsoleManager::Get().FindConsoleVariable(Name))
	{
		return Var->GetFloat();
	}
	return DefaultVal;
}

void ABrickGIDebugShowcase::SetCVarFloat(const TCHAR* Name, float Value)
{
	if (IConsoleVariable* Var = IConsoleManager::Get().FindConsoleVariable(Name))
	{
		Var->Set(Value, ECVF_SetByCode);
	}
}
